"""Tests for describe.py and build.py: what needs a description, the batch loop, traces and the page."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import support  # noqa: F401  (puts scripts/ on sys.path)
from scan_runner import DEMO_SHOP, SCAN_SCRIPT

from code_map.descriptions import (
    Target,
    call_note,
    description_targets,
    is_trivial,
    likely_earlier_id,
    next_batch,
    progress,
    short_id,
)
from code_map.page import render_page, viewer_descriptions, viewer_flows

DESCRIBE_SCRIPT = SCAN_SCRIPT.parent / "describe.py"
BUILD_SCRIPT = SCAN_SCRIPT.parent / "build.py"


def method(name: str, cls: str = "p.OrderService", **fields: Any) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"name": name, "cls": cls, "line": 10, "endLine": 20, "mods": ["public"], "hash": "h"}
    entry.update(fields)
    return entry


def scan_data(methods: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    classes = {
        "p.OrderService": {"layer": "service", "kind": "class", "module": "orders", "hash": "c1"},
        "p.OrderController": {"layer": "controller", "kind": "class", "module": "orders", "hash": "c2"},
        "p.Order": {"layer": "entity", "kind": "class", "module": "orders", "hash": "c3"},
        "p.Mapper": {"layer": "mapper", "kind": "interface", "module": "orders", "hash": "c4"},
        "p.App": {"layer": "app", "kind": "class", "module": "orders", "hash": "c5"},
    }
    return {"classes": classes, "methods": methods, "modules": [{"id": "orders", "name": "Orders"}]}


class TrivialFunctionTest(unittest.TestCase):
    def assert_trivial(self, expected: bool, entry: Dict[str, Any]) -> None:
        self.assertIs(is_trivial(entry, scan_data({})), expected, entry)

    def test_plain_accessors_are_trivial(self) -> None:
        self.assert_trivial(True, method("getId", line=1, endLine=3, snippet="Long getId() { return id; }"))
        self.assert_trivial(True, method("setId", line=1, endLine=3, snippet="void setId(Long id) { this.id = id; }"))
        self.assert_trivial(
            True, method("withId", line=1, endLine=2, snippet="X withId(Long i) { this.id = i; return this; }")
        )

    def test_accessor_with_logic_is_not_trivial(self) -> None:
        self.assert_trivial(False, method("getTotal", line=1, endLine=3, snippet="int getTotal() { return a + b; }"))
        self.assert_trivial(False, method("getTotal", line=1, endLine=9, snippet="int getTotal() { return total; }"))

    def test_without_snippet_only_core_layers_keep_accessors(self) -> None:
        self.assert_trivial(False, method("getId", line=1, endLine=2))
        self.assert_trivial(True, method("getId", cls="p.Mapper", line=1, endLine=2))

    def test_other_trivial_kinds(self) -> None:
        self.assert_trivial(True, method("toString"))
        self.assert_trivial(True, method("save", builtin=True))
        self.assert_trivial(True, method("OrderService", ctor=True, line=1, endLine=5))
        self.assert_trivial(False, method("OrderService", ctor=True, line=1, endLine=12))
        self.assert_trivial(True, method("total", cls="p.Order"))

    def test_interface_method_is_described_on_its_implementation(self) -> None:
        data = scan_data({})
        data["classes"]["p.Mapper"]["implementedBy"] = ["p.MapperImpl"]
        self.assertTrue(is_trivial(method("find", cls="p.Mapper"), data))


class TargetsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.data = scan_data(
            {
                "p.OrderService#place(Order)": method("place"),
                "p.OrderService#check()": method("check", mods=["private"], line=1, endLine=3),
                "p.OrderController#create(Order)": method("create", cls="p.OrderController", endpoint={"path": "/"}),
                "p.Mapper#find(Long)": method("find", cls="p.Mapper"),
            }
        )

    def ids(self, scope: str) -> List[str]:
        return [target.id for target in description_targets(self.data, scope)]

    def test_core_scope_order(self) -> None:
        self.assertEqual(
            self.ids("core"),
            [
                "p.OrderController",
                "p.OrderService",
                "p.Mapper",
                "p.Order",  # entity is not ranked, so it comes after every ranked layer
                "p.OrderController#create(Order)",  # endpoints before other functions
                "p.OrderService#place(Order)",
                "module:orders",
                "app",
            ],
        )

    def test_all_scope_adds_helpers_and_other_layers(self) -> None:
        functions = [target_id for target_id in self.ids("all") if "#" in target_id]
        self.assertEqual(
            functions,
            [
                "p.OrderController#create(Order)",
                "p.OrderService#check()",
                "p.OrderService#place(Order)",
                "p.Mapper#find(Long)",
            ],
        )

    def test_module_hash_changes_when_a_class_moves(self) -> None:
        before = description_targets(self.data, "core")[-2].hash
        self.data["classes"]["p.Mapper"]["module"] = "other"
        self.assertNotEqual(description_targets(self.data, "core")[-2].hash, before)

    def test_progress_and_batches(self) -> None:
        descriptions = {
            "p.OrderController": {"text": "t", "hash": "c2"},
            "p.OrderService": {"text": "t", "hash": "old"},
        }
        state = progress(self.data, descriptions, "core")
        self.assertEqual(state.done, 1)
        self.assertEqual([target.id for target in state.outdated], ["p.OrderService"])
        self.assertEqual(len(state.missing), 6)
        self.assertEqual([target.id for target in next_batch(state, 2)], ["p.OrderService", "p.Mapper"])
        # Modules and the app come only once every class and function is described.
        modules_only = state._replace(outdated=[], missing=[Target("module:orders", "module", "x")])
        self.assertEqual([target.id for target in next_batch(modules_only, 5)], ["module:orders"])


class CallTextTest(unittest.TestCase):
    def test_likely_earlier_id_of_renamed_and_moved_items(self) -> None:
        orphans = ["p.S#get(Long)", "p.S#drop(String)", "old.Audit", "old.Audit#log(Long)", "x.Twin", "y.Twin"]
        self.assertEqual(likely_earlier_id("p.S#find(Long)", orphans), "p.S#get(Long)")
        self.assertEqual(likely_earlier_id("new.Audit", orphans), "old.Audit")
        self.assertEqual(likely_earlier_id("new.Audit#log(Long)", orphans), "old.Audit#log(Long)")
        self.assertIsNone(likely_earlier_id("p.S#find(Long,Long)", orphans), "other parameters")
        self.assertIsNone(likely_earlier_id("q.Twin", orphans), "two old classes could match")
        self.assertIsNone(likely_earlier_id("p.S#a(Long)", [*orphans, "p.S#b(Long)"]), "two old functions could match")
        self.assertIsNone(likely_earlier_id("p.T#get(Long)", orphans), "another class with another name")

    def test_short_id(self) -> None:
        self.assertEqual(short_id("com.acme.OrderService#place(Order, int)"), "OrderService.place")

    def test_call_note(self) -> None:
        self.assertEqual(call_note({"to": "x"}), "")
        self.assertEqual(call_note({"via": "kafka"}), " [via kafka]")
        self.assertEqual(
            call_note({"via": "kafka", "topic": "orders", "maybe": True, "of": 2, "selfCall": ["@Transactional"]}),
            " [via kafka orders; one of 2 implementations; same-class call: @Transactional NOT applied]",
        )


class CallTreeTest(unittest.TestCase):
    def test_a_shared_helper_is_listed_once(self) -> None:
        from describe import CallTreePrinter  # noqa: PLC0415  (scripts/ is on sys.path once support is imported)

        # Six layers of six functions, each calling all six of the next layer: 42 functions, ~56,000 paths.
        methods = {
            f"C#m{layer}_{i}()": {
                "cls": "C",
                "name": f"m{layer}_{i}",
                "calls": [{"to": f"C#m{layer + 1}_{j}()", "line": 1} for j in range(6)] if layer < 6 else [],
            }
            for layer in range(7)
            for i in range(6)
        }
        project = mock.Mock(data={"methods": methods, "classes": {"C": {"layer": "service"}}}, descriptions={})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            CallTreePrinter(project, 6).print_tree("C#m0_0()")
        lines = output.getvalue().splitlines()
        self.assertLess(len(lines), 300)
        self.assertEqual(lines[:3], ["- C#m0_0()", "  - C#m1_0()", "    - C#m2_0()"])
        self.assertIn("    - C#m2_0()  (its calls are listed above)", lines)
        self.assertEqual(sum(1 for line in lines if line.strip() == "- C#m5_0()"), 1, "expanded once")


class PageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.data = scan_data({"p.OrderService#place(Order)": method("place")})

    def test_descriptions_flag_outdated_and_drop_removed(self) -> None:
        shown, outdated = viewer_descriptions(
            self.data,
            {
                "p.OrderService": {"text": "Places orders", "hash": "c1"},
                "p.OrderService#place(Order)": {"text": "Old", "hash": "older"},
                "p.Gone#x()": {"text": "Removed", "hash": "h"},
            },
        )
        self.assertEqual(
            shown,
            {
                "p.OrderService": {"t": "Places orders", "s": False},
                "p.OrderService#place(Order)": {"t": "Old", "s": True},
            },
        )
        self.assertEqual(outdated, 1)

    def test_flows_lose_removed_steps(self) -> None:
        flows = [
            {"id": "a", "title": "Kept", "steps": [{"m": "p.OrderService#place(Order)"}]},
            {"id": "b", "title": "Partly gone", "steps": [{"m": "p.OrderService#place(Order)"}, {"m": "p.Gone#x()"}]},
            {"id": "c", "steps": [{"m": "p.Gone#x()"}]},
        ]
        shown, broken = viewer_flows(self.data, flows)
        self.assertEqual(
            [(flow["id"], flow["outdated"], len(flow["steps"])) for flow in shown], [("a", False, 1), ("b", True, 1)]
        )
        self.assertEqual(broken, ["Partly gone", "c"])

    def test_hand_edited_descriptions_and_flows_do_not_stop_the_build(self) -> None:
        shown, outdated = viewer_descriptions(
            self.data, {"p.OrderService": "Written by hand", "p.OrderService#place(Order)": 3, "app": {"hash": "x"}}
        )
        self.assertEqual((shown, outdated), ({"p.OrderService": {"t": "Written by hand", "s": True}}, 1))
        self.assertEqual(viewer_descriptions(self.data, ["not", "a", "map"]), ({}, 0))
        flows = [
            {"title": "No id", "steps": [{"m": "p.OrderService#place(Order)", "text": "Place it."}]},
            {"id": 7, "steps": [{"m": "p.OrderService#place(Order)"}, {"m": ["not", "an", "id"]}]},
            {"id": "steps-as-text", "steps": ["p.OrderService#place(Order)"]},
            {"id": "no-steps"},
            "not a flow",
        ]
        shown_flows, broken = viewer_flows(self.data, flows)
        self.assertEqual(
            [(flow["id"], flow["title"], flow["outdated"], flow["steps"][0]["text"]) for flow in shown_flows],
            [("flow-1", "No id", False, "Place it."), ("7", "7", True, "")],
        )
        self.assertEqual(broken, ["7", "steps-as-text", "no-steps", "flow 5 (not a flow)"])
        self.assertEqual(viewer_flows(self.data, {"id": "a map"}), ([], ["flows.json (not a list of flows)"]))

    def test_render_escapes_closing_tags(self) -> None:
        page = render_page("<script>const D = /*__DATA__*/null;</script>", {"code": "</script><b>"})
        self.assertEqual(page, '<script>const D = {"code":"<\\/script><b>"};</script>')

    def test_render_escapes_comment_openers(self) -> None:
        data = {"code": 'String page = "<!-- x --><script>";'}
        page = render_page("<script>const D = /*__DATA__*/null;</script>", data)
        self.assertNotIn("<!--", page)
        literal = page[len("<script>const D = ") : -len(";</script>")]
        self.assertEqual(json.loads(literal), data)

    def test_render_needs_the_placeholder(self) -> None:
        with self.assertRaises(ValueError):
            render_page("<html></html>", {})


class CommandLineTest(unittest.TestCase):
    """describe.py and build.py run on a scanned copy of the demo shop."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "demo-shop"
        shutil.copytree(
            DEMO_SHOP, cls.root, ignore=shutil.ignore_patterns("project-map.html", "data.json", "cache.json")
        )
        (cls.root / ".project-map" / "descriptions.json").unlink()
        cls.run_script(SCAN_SCRIPT, str(cls.root))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def run_script(cls, script: Path, *args: str, check: bool = True) -> str:
        result = subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if check and result.returncode != 0:
            raise AssertionError(result.stderr)
        return result.stdout + result.stderr

    def describe(self, *args: str) -> str:
        return self.run_script(DESCRIBE_SCRIPT, args[0], str(self.root), *args[1:])

    def test_batch_loop(self) -> None:
        self.assertIn("core scope: 0 described", self.describe("status"))
        self.assertIn("3 items in this batch (0 out of date)", self.describe("pending", "--limit", "3"))
        pending = json.loads((self.root / ".project-map" / "pending.json").read_text(encoding="utf-8"))
        first = pending["items"][0]
        self.assertEqual(first["kind"], "class")

        answers = self.root / ".project-map" / "answers.json"
        answers.write_text(
            json.dumps({first["id"]: "  Handles   orders. ", "no.Such#id()": "x", "skip": ""}), encoding="utf-8"
        )
        output = self.describe("apply")
        self.assertIn(
            "Saved 1 descriptions. Unknown ids skipped: no.Such#id() Empty or non-text descriptions skipped: skip",
            output,
        )
        self.assertFalse(answers.exists(), "the default answers file is removed after apply")
        saved = json.loads((self.root / ".project-map" / "descriptions.json").read_text(encoding="utf-8"))
        self.assertEqual(saved[first["id"]]["text"], "Handles orders.")

        kept = self.root / "my-answers.json"
        kept.write_text(json.dumps({first["id"]: "Changed."}), encoding="utf-8")
        self.describe("apply", "--file", str(kept))
        self.assertTrue(kept.exists(), "an answers file passed with --file is kept")

    def test_pending_offers_the_description_of_a_renamed_function(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            shutil.copytree(self.root, root)
            old_id = "com.acme.shop.customer.CustomerService#loadCustomer(Long)"
            (root / ".project-map" / "descriptions.json").write_text(
                json.dumps({old_id: {"text": "Loads a customer.", "hash": "old"}}), encoding="utf-8"
            )
            self.run_script(DESCRIBE_SCRIPT, "pending", str(root), "--limit", "500")
            pending = json.loads((root / ".project-map" / "pending.json").read_text(encoding="utf-8"))
            items = {item["id"]: item for item in pending["items"]}
            renamed = items["com.acme.shop.customer.CustomerService#getCustomer(Long)"]
            self.assertEqual((renamed["previousId"], renamed["previousDescription"]), (old_id, "Loads a customer."))
            self.assertNotIn("previousId", items["com.acme.shop.customer.CustomerService#register(SignupRequest)"])

    def test_unreadable_descriptions_are_never_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            shutil.copytree(self.root, root)
            descriptions = root / ".project-map" / "descriptions.json"
            conflicted = '<<<<<<< HEAD\n{"a": {"text": "x", "hash": "h"}}\n=======\n'
            descriptions.write_text(conflicted, encoding="utf-8")
            (root / ".project-map" / "answers.json").write_text('{"app": "An app."}', encoding="utf-8")
            output = self.run_script(DESCRIBE_SCRIPT, "apply", str(root), check=False)
            self.assertIn("is not valid JSON", output)
            self.assertEqual(descriptions.read_text(encoding="utf-8"), conflicted)

    def test_endpoints(self) -> None:
        output = self.describe("endpoints")
        self.assertIn("POST    /api/orders", output)
        self.assertIn("Triggered automatically:", output)

    def test_trace(self) -> None:
        output = self.describe("trace", "OrderController#placeOrder", "--depth", "2")
        lines = output.splitlines()
        self.assertEqual(
            lines[:4],
            [
                "- com.acme.shop.order.OrderController#placeOrder(PlaceOrderRequest) [POST /api/orders]"
                "  -- Places a new order for the logged-in customer.",
                "  ~ wrapped by aspect AuditAspect.logRequest",
                "  - com.acme.shop.order.OrderServiceImpl#placeOrder(PlaceOrderRequest)",
                "    => outside: ApplicationEventPublisher.publishEvent OrderPlacedEvent",
            ],
        )
        self.assertIn(
            "    - com.acme.shop.order.OrderEventPublisher#orderPlaced(Order)\n      => outside: KafkaTemplate.send",
            output,
        )
        self.assertIn("[event: OrderPlacedEvent] [via event OrderPlacedEvent]\n      ...", output)

    def test_trace_ambiguous_and_unknown(self) -> None:
        self.assertIn("Several matches, be more specific:", self.describe("trace", "Controller"))
        output = self.run_script(DESCRIBE_SCRIPT, "trace", str(self.root), "NoSuchThing", check=False)
        self.assertIn("No function id contains: NoSuchThing", output)

    def test_build_writes_the_page(self) -> None:
        output = self.run_script(BUILD_SCRIPT, str(self.root), "--title", "Demo")
        self.assertIn("project-map.html", output)
        page = (self.root / ".project-map" / "project-map.html").read_text(encoding="utf-8")
        self.assertNotIn("/*__DATA__*/null", page)
        self.assertIn('"title":"Demo"', page)

    def test_broken_hand_edited_files_stop_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            shutil.copytree(self.root, root)
            self.run_script(BUILD_SCRIPT, str(root))
            page = root / ".project-map" / "project-map.html"
            good_page = page.read_text(encoding="utf-8")
            for name in ("flows.json", "descriptions.json"):
                broken = root / ".project-map" / name
                broken.write_text('[{"id": "a", "title": ', encoding="utf-8")
                output = self.run_script(BUILD_SCRIPT, str(root), check=False)
                self.assertIn(f"Cannot build the page: {broken} is not valid JSON (", output)
                self.assertIn("line 1 column", output)
                self.assertEqual(page.read_text(encoding="utf-8"), good_page, "the previous page is kept")
                broken.write_text("[]" if name == "flows.json" else "{}", encoding="utf-8")

    def test_broken_answers_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            shutil.copytree(self.root, root)
            answers = root / ".project-map" / "answers.json"
            answers.write_text('{"app": "An app",}', encoding="utf-8")
            output = self.run_script(DESCRIBE_SCRIPT, "apply", str(root), check=False)
            self.assertIn("Cannot read answers:", output)
            self.assertIn("is not valid JSON", output)
            self.assertTrue(answers.exists(), "the answers are kept so they can be fixed")

    def test_missing_scan(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            result = subprocess.run(
                [sys.executable, str(BUILD_SCRIPT), empty], capture_output=True, text=True, check=False
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No scan found", result.stderr)


if __name__ == "__main__":
    unittest.main()
