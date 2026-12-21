# regression for CAB-3237
import unittest

if __package__:
    from . import server
else:
    import server


class NonDictRequestRegressionTests(unittest.TestCase):
    def test_regression_cab_3237_non_dict_request(self):
        for value in ([], None, "x", 5):
            with self.subTest(value=value):
                reply = server.handle(value)
                self.assertEqual(reply["error"]["code"], -32600)
                self.assertIsNone(reply["id"])
