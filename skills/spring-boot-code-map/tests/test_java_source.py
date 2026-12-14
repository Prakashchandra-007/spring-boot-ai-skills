"""Unit tests for code_map.java_source: masking, brackets, splitting, annotations, literals."""

from __future__ import annotations

import unittest

import support  # noqa: F401  (puts scripts/ on sys.path)

from code_map.java_source import (
    argument_expressions,
    clean_javadoc,
    find_closing_bracket,
    first_paren_outside_annotations,
    first_string_argument,
    mask_source,
    named_argument,
    parse_annotations,
    remove_annotations,
    simple_type_name,
    split_top_level,
    string_literals,
    text_hash,
)


class MaskSourceTest(unittest.TestCase):
    def test_all_views_keep_length_and_line_breaks(self) -> None:
        source = 'a(); // c\n/* x\n y */ s = "q\\"x"; c = \'"\';\n"""\ntext { }\n"""'
        masked = mask_source(source)
        for view in (masked.without_comments, masked.code_only):
            self.assertEqual(len(view), len(source))
            self.assertEqual(
                [i for i, ch in enumerate(view) if ch == "\n"], [i for i, ch in enumerate(source) if ch == "\n"]
            )

    def test_line_comment_is_blanked_in_both_views(self) -> None:
        masked = mask_source("call(); // other(x)")
        self.assertEqual(masked.code_only.rstrip(), "call();")
        self.assertEqual(masked.without_comments.rstrip(), "call();")

    def test_block_comment_is_blanked_and_keeps_newlines(self) -> None:
        masked = mask_source("a /* b\nc */ d")
        self.assertEqual(masked.code_only, "a     \n     d")

    def test_string_contents_blanked_only_in_code_view(self) -> None:
        masked = mask_source('x = "a // not comment";')
        self.assertEqual(masked.code_only, 'x = "                ";')
        self.assertEqual(masked.without_comments, 'x = "a // not comment";')

    def test_escaped_quote_does_not_end_string(self) -> None:
        masked = mask_source('s = "a\\"b"; call();')
        self.assertIn("call();", masked.code_only)
        self.assertEqual(masked.code_only.count('"'), 2)

    def test_char_literal_with_double_quote(self) -> None:
        masked = mask_source("char c = '\"'; call();")
        self.assertIn("call();", masked.code_only)

    def test_text_block_contents_are_blanked(self) -> None:
        masked = mask_source('s = """\n  {braces}\n  """; call();')
        self.assertNotIn("{", masked.code_only)
        self.assertIn("call();", masked.code_only)

    def test_javadoc_is_recorded_but_empty_block_comment_is_not(self) -> None:
        masked = mask_source("/** Doc. */ int a; /**/ int b; /* plain */")
        self.assertEqual([doc.text for doc in masked.javadocs], ["/** Doc. */"])
        self.assertEqual(masked.javadocs[0].start, 0)

    def test_unclosed_comment_runs_to_end(self) -> None:
        self.assertEqual(mask_source("a /* never closed").code_only, "a                ")


class BracketAndSplitTest(unittest.TestCase):
    def test_find_closing_bracket_handles_nesting(self) -> None:
        text = "f(a(b), [c], {d})"
        self.assertEqual(find_closing_bracket(text, 1), len(text) - 1)
        self.assertEqual(find_closing_bracket(text, 3), 5)

    def test_find_closing_bracket_returns_last_index_when_unbalanced(self) -> None:
        self.assertEqual(find_closing_bracket("((a)", 0), 3)

    def test_split_top_level_ignores_nested_separators(self) -> None:
        self.assertEqual(split_top_level("a(1, 2), b, {c, d}"), ["a(1, 2)", "b", "{c, d}"])

    def test_split_top_level_generics_only_when_asked(self) -> None:
        self.assertEqual(split_top_level("Map<K, V> m, int x", split_generics=True), ["Map<K, V> m", "int x"])
        self.assertEqual(split_top_level("Map<K, V> m", split_generics=False), ["Map<K", "V> m"])

    def test_split_top_level_drops_empty_parts(self) -> None:
        self.assertEqual(split_top_level(" a ,, b , "), ["a", "b"])


class AnnotationTest(unittest.TestCase):
    def test_parse_annotations_reads_names_and_arguments(self) -> None:
        header = '@Service("orders") @org.x.Primary\n@Scheduled( cron = "0 0 * * * *" )'
        masked = mask_source(header)
        self.assertEqual(
            parse_annotations(masked.without_comments, masked.code_only),
            [["Service", '"orders"'], ["Primary", ""], ["Scheduled", 'cron = "0 0 * * * *"']],
        )

    def test_parse_annotations_skips_annotation_type_declaration(self) -> None:
        masked = mask_source("public @interface Tracked")
        self.assertEqual(parse_annotations(masked.without_comments, masked.code_only), [])

    def test_remove_annotations_keeps_the_rest(self) -> None:
        self.assertEqual(" ".join(remove_annotations("@A @B(x = f(1)) public void run()").split()), "public void run()")
        self.assertIn("@interface", remove_annotations("public @interface Tracked"))

    def test_first_paren_outside_annotations(self) -> None:
        self.assertEqual(first_paren_outside_annotations('@A("x") @B Foo get(@P("id") int id)'), 18)
        self.assertEqual(first_paren_outside_annotations("@A(1) int count"), -1)


class TypeAndDocTest(unittest.TestCase):
    def test_simple_type_name(self) -> None:
        self.assertEqual(simple_type_name("java.util.List<Order>[]"), "List")
        self.assertEqual(simple_type_name("Order..."), "Order")
        self.assertEqual(simple_type_name(None), "")
        self.assertEqual(simple_type_name("  "), "")

    def test_clean_javadoc_keeps_description_only(self) -> None:
        doc = "/**\n * Places an <b>order</b> using {@code Cart}.\n * {@inheritDoc}\n * @param x ignored\n */"
        self.assertEqual(clean_javadoc(doc), "Places an order using Cart.")

    def test_clean_javadoc_keeps_generics_in_code_and_decodes_entities(self) -> None:
        self.assertEqual(
            clean_javadoc("/** Returns {@code Map<String, List<Order>>}. */"), "Returns Map<String, List<Order>>."
        )
        self.assertEqual(clean_javadoc("/** Returns a {@literal List<Order>}. */"), "Returns a List<Order>.")
        self.assertEqual(
            clean_javadoc("/** Returns a List&lt;Order&gt; &amp; more. */"), "Returns a List<Order> & more."
        )
        self.assertEqual(clean_javadoc("/** See {@link Order#total()}. */"), "See Order#total().")

    def test_clean_javadoc_is_capped(self) -> None:
        self.assertEqual(len(clean_javadoc("/** " + "word " * 200 + "*/")), 400)


class AnnotationArgumentTest(unittest.TestCase):
    def test_string_literals(self) -> None:
        self.assertEqual(string_literals('a = "x", b = {"y", "z"}'), ["x", "y", "z"])
        self.assertEqual(string_literals(None), [])

    def test_named_argument_unquotes_and_joins(self) -> None:
        self.assertEqual(named_argument('value = {"/a", "/b"}, method = GET', "value"), "/a, /b")
        self.assertEqual(named_argument("fixedDelay = 5000", "fixedDelay"), "5000")
        self.assertIsNone(named_argument('"x"', "value"))

    def test_first_string_argument(self) -> None:
        self.assertEqual(first_string_argument('"orders"'), "orders")
        self.assertEqual(first_string_argument('name = "a", value = "b"', ("name", "value")), "a")
        self.assertIsNone(first_string_argument('produces = "json"'))
        self.assertIsNone(first_string_argument(""))

    def test_argument_expressions(self) -> None:
        self.assertEqual(argument_expressions('topics = {"a", Topics.B}', ("topics",)), ['"a"', "Topics.B"])
        self.assertEqual(argument_expressions('"/x"', ("value", "path")), ['"/x"'])
        self.assertEqual(argument_expressions('produces = "json"', ("value", "path")), [])
        self.assertEqual(argument_expressions("", ("value",)), [])

    def test_text_hash_is_short_and_stable(self) -> None:
        self.assertEqual(text_hash("abc"), "a9993e364706816a")


if __name__ == "__main__":
    unittest.main()
