import unittest

from money import line_total_cents


class LineTotalTests(unittest.TestCase):
    def test_three_items(self):
        self.assertEqual(line_total_cents(399, 3), 1197)

    def test_zero_quantity(self):
        self.assertEqual(line_total_cents(399, 0), 0)
