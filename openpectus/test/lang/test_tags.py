import decimal
import unittest
import logging

from openpectus.lang.exec.tags import (
    Tag,
    TagValue,
    difference_rel_close,
    difference_abs_close
)

logging.basicConfig(format=' %(name)s :: %(levelname)-8s :: %(message)s')
logging.getLogger("openpectus.lang.exec.units").setLevel(logging.INFO)


class TestTagValueType(unittest.TestCase):
    def test_float(self):
        tag = Tag("TestFloat", value=9.87, unit="kg")
        assert type(tag.value).__name__ == "float"

        # how is TagValue created?
        # - by Tag.as_readonly() when collect_tag_updates runs (each tick)
        # - when values are stored in RuntimeRecord/RuntimeRecordState

        tag_value = tag.as_readonly()
        assert type(tag_value.value).__name__ == "float"

    def test_Decimal(self):
        tag = Tag("TestFloat", value=decimal.Decimal(9.87), unit="kg")
        assert type(tag.value).__name__ == "Decimal"

        tag_value = tag.as_readonly()
        assert type(tag_value.value).__name__ == "Decimal"

class TestTagValueDifferences(unittest.TestCase):
    def test_difference_abs_close(self):
        self.assertEqual(difference_abs_close(1.0, 1.0, 2), True)
        self.assertEqual(difference_abs_close(1.0, 1.0, 6), True)
        self.assertEqual(difference_abs_close(1.0, 1.0, 10), True)

        self.assertEqual(difference_abs_close(1, 2, 2), False)
        self.assertEqual(difference_abs_close(1, 2, 1), False)

        self.assertEqual(difference_abs_close(0.01, 0.02, 1), True)
        self.assertEqual(difference_abs_close(0.01, 0.02, 2), True)
        self.assertEqual(difference_abs_close(0.01, 0.02, 3), False)
        self.assertEqual(difference_abs_close(0.01, 0.02, 5), False)

        self.assertEqual(difference_abs_close(1e-4, 1e-6, 6), False)
        self.assertEqual(difference_abs_close(1e-4, 1e-6, 4), True)

    def test_difference_rel_close(self):
        self.assertEqual(difference_rel_close(1.0, 1.0, 2), True)
        self.assertEqual(difference_rel_close(1.0, 1.0, 6), True)
        self.assertEqual(difference_rel_close(1.0, 1.0, 10), True)
        self.assertEqual(difference_rel_close(1.0, 1.0, 100), True)

        self.assertEqual(difference_rel_close(100.0, 100.1, 1), True)
        self.assertEqual(difference_rel_close(100.0, 100.1, 10), True)
        self.assertEqual(difference_rel_close(100.0, 100.1, 0.1), True)
        self.assertEqual(difference_rel_close(100.0, 100.1, 0.09), False)

        self.assertEqual(difference_rel_close(3456.0, 3456.001, 0.01), True)
        self.assertEqual(difference_rel_close(3456.0, 3456.001, 0.0001), True)
        self.assertEqual(difference_rel_close(3456.0, 3456.001, 0.00001), False)

        self.assertEqual(difference_rel_close(1e6, 1e6 + 1, 0.001), True)
        self.assertEqual(difference_rel_close(1e6, 1e6 + 1, 0.0001), True)
        self.assertEqual(difference_rel_close(1e6, 1e6 + 1, 0.00001), False)

        self.assertEqual(difference_rel_close(1e-4, 1e-6, 100), True)
        self.assertEqual(difference_rel_close(1e-4, 1e-6, 10), False)
        self.assertEqual(difference_rel_close(1e-4, 1e-6, 1), False)
        self.assertEqual(difference_rel_close(1e-4, 1e-6, 0.001), False)
