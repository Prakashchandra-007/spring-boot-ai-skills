"""Unit tests for code_map.java_parser: types, fields, methods, calls, snippets."""

from __future__ import annotations

import unittest
from typing import List, Optional, Tuple

from support import java, parse_class

from code_map.java_parser import (
    LineIndex,
    ParseOptions,
    find_calls,
    local_variable_types,
    make_snippet,
    parse_java_file,
    parse_parameters,
    split_supertypes,
)
from code_map.java_source import mask_source

SERVICE = """
package com.acme.orders;

import com.acme.shared.Money;
import java.util.*;

/** Handles orders. */
@Service("orders")
public class OrderService extends BaseService implements Api, Audited<Order> {
    private static final String TOPIC = "orders.v1";
    @Autowired
    private final OrderRepository repository;
    private int a, b;

    public OrderService(OrderRepository repository) {
        this.repository = repository;
    }

    /** Places an order. */
    @Transactional
    public <T extends Money> Order place(final Long id, @Valid List<Item> items, String... tags) throws IOException {
        Order order = repository.findById(id).orElseThrow();
        var copy = new Order();
        items.forEach(this::check);
        save(order, "x");
        return order;
    }

    abstract void check(Item item);
}
"""


class TypeDeclarationTest(unittest.TestCase):
    def test_class_header(self) -> None:
        record = parse_class(SERVICE)
        self.assertEqual(record["fqcn"], "com.acme.orders.OrderService")
        self.assertEqual(record["package"], "com.acme.orders")
        self.assertEqual(record["imports"], ["com.acme.shared.Money", "java.util.*"])
        self.assertEqual(record["kind"], "class")
        self.assertEqual(record["annotations"], [["Service", '"orders"']])
        self.assertEqual(record["extends"], "BaseService")
        self.assertEqual(record["implements"], ["Api", "Audited<Order>"])
        self.assertEqual(record["doc"], "Handles orders.")
        self.assertEqual(record["line"], 8)
        self.assertEqual(len(record["hash"]), 16)

    def test_split_supertypes_for_interface_and_class(self) -> None:
        self.assertEqual(split_supertypes("extends A, B<C, D>", "interface"), (None, ["A", "B<C, D>"]))
        self.assertEqual(split_supertypes("extends A implements B permits C", "class"), ("A", ["B"]))
        self.assertEqual(split_supertypes("<T>", "class"), (None, []))

    def test_nested_types_get_qualified_names(self) -> None:
        classes = parse_java_file(
            java("""
            package p;
            public class Outer {
                static class Inner { class Deep {} }
                enum Mode { A, B }
                record Point(int x, int y) {}
                @interface Marker {}
            }
            interface Other {}
        """),
            "Outer.java",
            ParseOptions(),
        )["classes"]
        self.assertEqual(
            [(c["name"], c["kind"], c["outer_class"]) for c in classes],
            [
                ("Outer", "class", None),
                ("Outer.Inner", "class", "Outer"),
                ("Outer.Inner.Deep", "class", "Outer.Inner"),
                ("Outer.Mode", "enum", "Outer"),
                ("Outer.Point", "record", "Outer"),
                ("Outer.Marker", "annotation", "Outer"),
                ("Other", "interface", None),
            ],
        )

    def test_class_literal_and_strings_are_not_declarations(self) -> None:
        classes = parse_java_file(
            java("""
            class A { Object t = B.class; String s = "class Fake {}"; }
        """),
            "A.java",
            ParseOptions(),
        )["classes"]
        self.assertEqual([c["name"] for c in classes], ["A"])

    def test_a_variable_named_record_is_not_a_declaration(self) -> None:
        classes = parse_java_file(
            java("""
            class A {
                void handle(Object record) {
                    if (record instanceof Order order) { process(order); }
                }
                record Pair<L, R>(L left, R right) {}
                record Point (int x, int y) {}
            }
        """),
            "A.java",
            ParseOptions(),
        )["classes"]
        self.assertEqual(
            [(c["name"], c["kind"]) for c in classes], [("A", "class"), ("A.Pair", "record"), ("A.Point", "record")]
        )
        self.assertEqual([call["method"] for call in classes[0]["methods"][0]["calls"]], ["process"])

    def test_annotation_arrays_before_the_class_keep_all_annotations(self) -> None:
        record = parse_class('@RestController @RequestMapping({"/v1", "/v2"}) class A { }')
        self.assertEqual(record["annotations"], [["RestController", ""], ["RequestMapping", '{"/v1", "/v2"}']])

    def test_unclosed_parenthesis_before_a_class_ends_its_annotations(self) -> None:
        record = parse_class('@Broken("x" @Keep class A { }')  # broken code: no crash, annotations after the "("
        self.assertEqual(record["annotations"], [["Keep", ""]])

    def test_class_hash_changes_with_method_body(self) -> None:
        before = parse_class("class A { int f() { return 1; } }")
        after = parse_class("class A { int f() { return 2; } }")
        self.assertNotEqual(before["hash"], after["hash"])
        self.assertNotEqual(before["methods"][0]["hash"], after["methods"][0]["hash"])


class FieldTest(unittest.TestCase):
    def test_fields_with_constants_and_annotations(self) -> None:
        fields = {f["name"]: f for f in parse_class(SERVICE)["fields"]}
        self.assertEqual(fields["TOPIC"]["constant_value"], "orders.v1")
        self.assertTrue(fields["TOPIC"]["is_static"])
        self.assertEqual(fields["repository"]["type"], "OrderRepository")
        self.assertEqual(fields["repository"]["annotations"], ["Autowired"])
        self.assertFalse(fields["repository"]["is_static"])

    def test_one_declaration_of_several_fields(self) -> None:
        fields = {f["name"]: f for f in parse_class(SERVICE)["fields"]}
        self.assertEqual((fields["a"]["type"], fields["b"]["type"]), ("int", "int"))
        record = parse_class(
            'class A { static final String X = "x", Y = "y"; Map<String, Integer> m = new HashMap<String, Integer>(), n;'
            " int c = f(1, 2), d[]; }"
        )
        fields = {f["name"]: (f["type"], f["constant_value"], f["is_static"]) for f in record["fields"]}
        self.assertEqual(
            fields,
            {
                "X": ("String", "x", True),
                "Y": ("String", "y", True),
                "m": ("Map<String, Integer>", None, False),
                "n": ("Map<String, Integer>", None, False),
                "c": ("int", None, False),
                "d": ("int", None, False),
            },
        )

    def test_field_initialised_with_block_is_one_field(self) -> None:
        record = parse_class('class A { Map<String, Integer> m = new HashMap<>() {{ put("a", 1); }}; int x; }')
        self.assertEqual([f["name"] for f in record["fields"]], ["m", "x"])
        self.assertEqual(record["methods"], [])

    def test_value_annotation_arguments_are_kept(self) -> None:
        field = parse_class('class A { @Value("${q}") private String queue; }')["fields"][0]
        self.assertEqual(field["annotation_args"], {"Value": '"${q}"'})
        self.assertIsNone(field["constant_value"])


class MethodTest(unittest.TestCase):
    def setUp(self) -> None:
        self.methods = {m["name"]: m for m in parse_class(SERVICE)["methods"]}

    def test_constructor(self) -> None:
        constructor = self.methods["<init>"]
        self.assertTrue(constructor["is_constructor"])
        self.assertEqual(constructor["return_type"], "")
        self.assertEqual(constructor["params"], [{"type": "OrderRepository", "name": "repository"}])

    def test_method_signature_and_doc(self) -> None:
        place = self.methods["place"]
        self.assertEqual(place["return_type"], "Order")
        self.assertEqual(place["modifiers"], ["public"])
        self.assertEqual(place["annotations"], [["Transactional", ""]])  # @Valid belongs to a parameter
        self.assertEqual(place["doc"], "Places an order.")
        self.assertEqual([p["type"] for p in place["params"]], ["Long", "List<Item>", "String[]"])
        self.assertFalse(place["is_abstract"])
        self.assertEqual((place["line"], place["end_line"]), (19, 26))  # from @Transactional to the closing brace

    def test_snippet_starts_after_javadoc(self) -> None:
        self.assertTrue(self.methods["place"]["snippet"].startswith("@Transactional\npublic <T extends Money>"))

    def test_abstract_method(self) -> None:
        check = self.methods["check"]
        self.assertTrue(check["is_abstract"])
        self.assertEqual(check["calls"], [])

    def test_locals_and_created_types(self) -> None:
        place = self.methods["place"]
        self.assertEqual(place["local_types"], {"order": "Order", "copy": "Order"})
        self.assertEqual(place["created_types"], ["Order"])

    def test_calls_in_body(self) -> None:
        calls = [(c["receiver"], c["method"], c["arg_count"]) for c in self.methods["place"]["calls"]]
        self.assertEqual(
            calls,
            [
                ("repository", "findById", 1),
                ("repository", "orElseThrow", 0),
                ("items", "forEach", 1),
                ("this", "check", -1),
                (None, "save", 2),
            ],
        )
        chained = self.methods["place"]["calls"][1]
        self.assertEqual(chained["via"], [{"method": "findById", "arg_count": 1}])

    def test_annotations_with_parentheses_before_the_parameters(self) -> None:
        record = parse_class(
            'class A { @GetMapping("/x") @Timed(value = "t") Foo get(@PathVariable("id") Long id) {} }'
        )
        method = record["methods"][0]
        self.assertEqual(method["annotations"], [["GetMapping", '"/x"'], ["Timed", 'value = "t"']])
        self.assertEqual(method["params"], [{"type": "Long", "name": "id"}])

    def test_statements_are_not_methods(self) -> None:
        record = parse_class("class A { static { init(); } { other(); } int x = compute(); }")
        self.assertEqual(record["methods"], [])

    def test_enum_constants_with_bodies(self) -> None:
        record = parse_class("""
            enum Status {
                NEW("n") { boolean last() { return false; } },
                DONE("d") { boolean last() { return true; } };
                private final String code;
                Status(String code) { this.code = code; }
                abstract boolean last();
                String code() { return code; }
            }
        """)
        self.assertEqual([m["name"] for m in record["methods"]], ["<init>", "last", "code"])
        self.assertEqual([f["name"] for f in record["fields"]], ["code"])

    def test_options_disable_and_cut_snippets(self) -> None:
        source = java("class A {\n    void f() {\n        a();\n        b();\n        c();\n    }\n}\n")
        without = parse_java_file(source, "A.java", ParseOptions(include_snippets=False))["classes"][0]
        self.assertNotIn("snippet", without["methods"][0])
        short = parse_java_file(source, "A.java", ParseOptions(snippet_lines=2))["classes"][0]
        self.assertEqual(short["methods"][0]["snippet"], "void f() {\n    a();\n    // ... (3 more lines)")


class ChainedCallTest(unittest.TestCase):
    @staticmethod
    def chained(body: str) -> List[Tuple[Optional[str], str, List[str]]]:
        """(receiver, method, methods it is called on the result of) for every call on a call result."""
        code = "{ " + body + " }"
        return [
            (call["receiver"], call["method"], [step["method"] for step in call["via"]])
            for call in find_calls(code, code, 0, LineIndex(code))
            if "via" in call
        ]

    def test_chain_from_a_variable_or_this(self) -> None:
        self.assertEqual(
            self.chained("svc.load(id)\n    .toDto().name();"),
            [("svc", "toDto", ["load"]), ("svc", "name", ["load", "toDto"])],
        )
        self.assertEqual(self.chained("this.repo.find().get();"), [("repo", "get", ["find"])])
        self.assertEqual(self.chained("this.load().go();"), [("this", "go", ["load"])])
        self.assertEqual(self.chained("super.load().go();"), [("super", "go", ["load"])])

    def test_chain_from_a_bare_call(self) -> None:
        self.assertEqual(self.chained("load(1).run();"), [(None, "run", ["load"])])
        self.assertEqual(self.chained("f(x -> load(x).run());"), [(None, "run", ["load"])])
        self.assertEqual(self.chained("a = b ? c().d() : e().f();"), [(None, "d", ["c"]), (None, "f", ["e"])])

    def test_call_on_a_new_object_reads_like_a_static_call(self) -> None:
        code = "{ new Cart<>(items).total(); new com.acme.Cart().total(); }"
        calls = [
            (call["receiver"], call["method"], "via" in call) for call in find_calls(code, code, 0, LineIndex(code))
        ]
        self.assertEqual(calls, [("Cart", "total", False), ("Cart", "total", False)])

    def test_unknown_starts_are_skipped(self) -> None:
        # A cast, a parenthesised expression, an array element, a qualified name, explicit type arguments
        # and an unbalanced ")" in broken code.
        for body in [
            "((Foo) o).q();",
            "return (a).b();",
            "a[0].b().c();",
            "x.y.z().w();",
            "Foo.<T>of().x();",
            "x).y();",
        ]:
            with self.subTest(body=body):
                self.assertEqual(self.chained(body), [])


class HelperTest(unittest.TestCase):
    def test_parse_parameters(self) -> None:
        self.assertEqual(
            parse_parameters('@RequestParam(name = "q", required = false) final String q, Map<String, List<X>> m'),
            [{"type": "String", "name": "q"}, {"type": "Map<String, List<X>>", "name": "m"}],
        )
        self.assertEqual(parse_parameters(""), [])

    def test_make_snippet_removes_common_indent(self) -> None:
        self.assertEqual(make_snippet("void f() {\n        a();\n    }", 80), "void f() {\n    a();\n}")
        self.assertIsNone(make_snippet("", 80))

    def test_local_variable_types(self) -> None:
        body = "{ List<Order> all = load(); for (Item item : items) {} try {} catch (IOException e) {} }"
        self.assertEqual(local_variable_types(body), {"all": "List<Order>", "item": "Item", "e": "IOException"})

    def test_find_calls_reads_arguments_and_string_literal(self) -> None:
        masked = mask_source('{ kafka.send("topic", key, build(a, b)); new Foo(x); }')
        calls = find_calls(masked.code_only, masked.without_comments, 0, LineIndex(masked.original))
        send = calls[0]
        self.assertEqual((send["receiver"], send["method"], send["arg_count"]), ("kafka", "send", 3))
        self.assertEqual(send["first_string"], "topic")
        self.assertEqual(send["args"], ['"topic"', "key", "build(a, b)"])
        self.assertEqual([c["method"] for c in calls], ["send", "build"])  # constructor call is not a method call

    def test_line_index(self) -> None:
        lines = LineIndex("a\nb\nc")
        self.assertEqual([lines.line_of(i) for i in (0, 1, 2, 4)], [1, 1, 2, 3])


if __name__ == "__main__":
    unittest.main()
