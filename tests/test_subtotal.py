import unittest

from money import subtotal_cents


class SubtotalTests(unittest.TestCase):
    def test_empty_cart(self):
        self.assertEqual(subtotal_cents([]), 0)

    def test_two_lines(self):
        self.assertEqual(subtotal_cents([125, 250]), 375)
