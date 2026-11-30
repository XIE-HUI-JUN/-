import unittest
from refresh import summarize, number
class TestContribution(unittest.TestCase):
    def test_partial_coverage(self):
        f={"holdings":[{"name":"甲","weight":10},{"name":"乙","weight":5}]}
        dm={"甲":("tse","1234"),"乙":("otc","5678")}
        q={("tse","1234"):{"price":103,"change":3,"quote_time":"test"}}
        result=summarize(f,dm,q)
        self.assertAlmostEqual(result["contribution"],0.3)
        self.assertAlmostEqual(result["coverage"],100*10/15)
        self.assertIsNone(result["holdings"][1]["contribution"])
    def test_empty(self):
        self.assertIsNone(summarize({"holdings":[]},{},{})["contribution"])
    def test_bad_quote(self):
        self.assertIsNone(number("-"))
        self.assertIsNone(number("nan"))
if __name__=="__main__":unittest.main()
