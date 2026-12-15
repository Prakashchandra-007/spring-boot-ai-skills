"""Find the project's Java files, build modules, versions and Spring configuration properties."""

from __future__ import annotations

import os
import re
from typing import Dict, Iterable, List, Optional, Tuple

# Folders that never hold hand-written application source.
SKIPPED_FOLDERS = {
    ".git",
    "target",
    "build",
    "out",
    "node_modules",
    ".idea",
    ".gradle",
    ".project-map",
    "bin",
    ".mvn",
    ".vscode",
    "generated",
    "generated-sources",
    "dist",
}
# Inside a Java source folder (src/main/java/...) a folder is a package, and packages such as com.acme.build or
# com.acme.out are ordinary code. There, only generated code is skipped.
SKIPPED_PACKAGE_FOLDERS = {"generated", "generated-sources"}
JAVA_SOURCE_FOLDER = re.compile(r"(^|/)src/[^/]+/java(/|$)")
NON_CODE_JAVA_FILES = {"package-info.java", "module-info.java"}
BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")
PROPERTIES_FILE = re.compile(r"(application|bootstrap).*\.(properties|ya?ml)$")
MAIN_PROPERTIES_FILE = re.compile(r"application\.(properties|ya?ml)$")


def find_java_files(root: str, include_tests: bool) -> List[str]:
    """Absolute paths of all .java files under ``root``, sorted, skipping build output and hidden folders."""
    found: List[str] = []
    for folder, subfolders, files in os.walk(root):
        relative_folder = os.path.relpath(folder, root).replace(os.sep, "/")
        skipped = SKIPPED_PACKAGE_FOLDERS if JAVA_SOURCE_FOLDER.search(relative_folder) else SKIPPED_FOLDERS
        subfolders[:] = [name for name in subfolders if name not in skipped and not name.startswith(".")]
        if not include_tests and _is_test_folder(relative_folder):
            continue
        found.extend(
            os.path.join(folder, name) for name in files if name.endswith(".java") and name not in NON_CODE_JAVA_FILES
        )
    return sorted(found)


def _is_test_folder(relative_folder: str) -> bool:
    return "/src/test/" in "/" + relative_folder + "/" or relative_folder.startswith("src/test")


def is_excluded(relative_path: str, excluded_parts: Iterable[str]) -> bool:
    """True when any ``--exclude`` text occurs in the file's path relative to the project root."""
    return any(part in relative_path for part in excluded_parts)


def build_module_of(relative_path: str) -> str:
    """The Maven/Gradle sub-project a file belongs to: the path before ``src/main/java`` (``.`` for the root)."""
    path = "/" + relative_path
    index = path.find("/src/main/java/")
    if index == -1:
        index = path.find("/src/")
    if index <= 0:
        return "."
    return path[1:index]


def decode_source(content: bytes) -> str:
    """Text of a source or configuration file, with ``\\n`` line ends.

    Files are read as UTF-8, without the byte order mark that Windows editors add (it would hide the
    ``package`` line). Old projects often keep files in Windows-1252 / ISO-8859-1, the Java default before
    Java 18 and still the default for .properties files, so text that is not valid UTF-8 is read that way
    instead of turning accented letters into "?". Old Mac ``\\r`` line ends count as line breaks too.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read_text(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as handle:
            return decode_source(handle.read())
    except OSError:
        return None


def read_build_versions(root: str, build_modules: List[str]) -> Dict[str, Optional[str]]:
    """Spring Boot version, Java version and build tool, from the first build file that names each."""
    info: Dict[str, Optional[str]] = {"springBoot": None, "java": None, "buildTool": None}
    for path in _build_files(root, build_modules):
        text = _read_text(path)
        if text is None:
            continue
        if path.endswith("pom.xml"):
            tool, spring_boot, java = "Maven", _maven_spring_boot_version(text), _maven_java_version(text)
        else:
            tool, spring_boot, java = "Gradle", _gradle_spring_boot_version(text), _gradle_java_version(text)
        info["buildTool"] = info["buildTool"] or tool
        info["springBoot"] = info["springBoot"] or spring_boot
        info["java"] = info["java"] or java
    return info


def _build_files(root: str, build_modules: List[str]) -> List[str]:
    folders = ["."] + [module for module in build_modules if module != "."]
    return [
        os.path.join(root, folder, name)
        for folder in folders
        for name in BUILD_FILES
        if os.path.isfile(os.path.join(root, folder, name))
    ]


def _first_group(text: str, patterns: Tuple[str, ...]) -> Optional[str]:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def _maven_spring_boot_version(pom: str) -> Optional[str]:
    version = _first_group(
        pom,
        (
            r"<artifactId>spring-boot-starter-parent</artifactId>\s*<version>([^<]+)</version>",
            r"<artifactId>spring-boot-dependencies</artifactId>\s*<version>([^<]+)</version>",
            r"<spring-boot\.version>([^<]+)</spring-boot\.version>",
        ),
    )
    return version.strip() if version else None


def _maven_java_version(pom: str) -> Optional[str]:
    version = _first_group(
        pom,
        (
            r"<java\.version>([^<]+)</java\.version>",
            r"<maven\.compiler\.(?:release|source)>([^<]+)<",
            # <release>17</release> in the compiler plugin's configuration (not a ${...} placeholder)
            r"(?s)<artifactId>maven-compiler-plugin</artifactId>(?:(?!</plugin>).)*?<(?:release|source)>([^<$]+)</",
        ),
    )
    return version.strip() if version else None


def _gradle_spring_boot_version(build_file: str) -> Optional[str]:
    return _first_group(build_file, (r"org\.springframework\.boot['\"]?\)?\s*version\s*['\"]([^'\"]+)",))


def _gradle_java_version(build_file: str) -> Optional[str]:
    version = _first_group(
        build_file,
        (
            # sourceCompatibility = '17' / JavaVersion.VERSION_17, and the toolchain in Groovy or Kotlin DSL:
            # languageVersion.set(JavaLanguageVersion.of(21)), languageVersion = JavaLanguageVersion.of(21)
            r"(?:sourceCompatibility|languageVersion\s*(?:=|\.set\()\s*JavaLanguageVersion\.of)\s*[=(]?\s*['\"]?"
            r"(?:JavaVersion\.VERSION_)?([\d_.]+)",
            r"\brelease(?:\s*=|\.set\()\s*(\d+)",  # options.release = 17 on the compile task
        ),
    )
    return version.replace("_", ".") if version else None


def load_spring_properties(root: str, build_modules: List[str]) -> Dict[str, str]:
    """Flattened ``application*`` / ``bootstrap*`` .properties and .yml values, used to resolve ``${...}``.

    The first file to set a key wins. Files are read per build module, ``application.properties`` /
    ``application.yml`` before profile-specific ones, so the default profile's values are used.
    """
    properties: Dict[str, str] = {}
    for path in _properties_files(root, build_modules):
        text = _read_text(path)
        if text is None:
            continue
        values = parse_properties(text) if path.endswith(".properties") else parse_simple_yaml(text)
        for key, value in values:
            properties.setdefault(key, value)
    return properties


def _properties_files(root: str, build_modules: List[str]) -> List[str]:
    paths: List[str] = []
    for module in build_modules or ["."]:
        folder = os.path.join(root, module, "src", "main", "resources")
        if not os.path.isdir(folder):
            continue
        names = sorted(os.listdir(folder), key=lambda name: (not MAIN_PROPERTIES_FILE.match(name), name))
        paths.extend(os.path.join(folder, name) for name in names if PROPERTIES_FILE.match(name))
    return paths


def parse_properties(text: str) -> List[Tuple[str, str]]:
    """``key=value`` / ``key: value`` pairs of a .properties file, in file order (comments skipped)."""
    pairs = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line[0] in "#!":
            continue
        match = re.match(r"([^=:\s]+)\s*[=:]\s*(.*)$", line)
        if match:
            pairs.append((match.group(1), match.group(2).strip()))
    return pairs


def parse_simple_yaml(text: str) -> List[Tuple[str, str]]:
    """Dotted ``key: value`` pairs of a YAML file, in file order.

    Covers what Spring configuration normally uses: nested maps, comments, quoted values and ``---``
    documents. List items and multi-line (``|`` / ``>``) values are skipped.
    """
    pairs = []
    parents: List[Tuple[int, str]] = []  # (indent, key) of the enclosing maps
    block_indent: Optional[int] = None  # indent of a "key: |" line while its multi-line text is skipped
    for line in text.splitlines():
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if block_indent is not None:
            if not stripped or indent > block_indent:
                continue
            block_indent = None
        if stripped == "---":
            parents = []
            continue
        if not stripped or stripped.startswith("#") or stripped.startswith("-"):
            continue
        match = re.match(r"\s*([\w.\-\[\]]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        while parents and parents[-1][0] >= indent:
            parents.pop()
        key = ".".join([parent for _, parent in parents] + [match.group(1)])
        value = match.group(2).strip()
        if value.startswith(("|", ">")):
            block_indent = indent
        elif value:
            pairs.append((key, _yaml_scalar(value)))
        else:
            parents.append((indent, match.group(1)))
    return pairs


def _yaml_scalar(value: str) -> str:
    """A one-line YAML value without quotes or a trailing comment (a ``#`` inside quotes is kept)."""
    if value[:1] in "'\"":
        closing = value.find(value[0], 1)
        if closing > 0:
            return value[1:closing]
    return re.sub(r"\s+#.*$", "", value).strip().strip("'\"")
