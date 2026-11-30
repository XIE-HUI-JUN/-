import unittest
from refresh import summarize, number, parse_holdings
from bs4 import BeautifulSoup
class TestContribution(unittest.TestCase):
    def test_partial_coverage(self):
        f={"holdings":[{"name":"甲","weight":10},{"name":"乙","weight":5}]}
        dm={"甲":("tse","1234"),"乙":("otc","5678")}
        q={("tse","1234"):{"price":103,"change":3,"quote_time":"test"}}
        result=summarize(f,dm,q)
        self.assertAlmostEqual(result["contribution"],0.3)
        self.assertAlmostEqual(result["coverage"],100*10/15)
        self.assertIsNone(result["holdings"][1]["contribution"])
    def test_all_disclosed(self):
        for count in (5, 10, 15, 30):
            rows="".join(f"<tr><td>股票{i}</td><td>2%</td></tr>" for i in range(count))
            html="<p>持股日期：2026/10/31</p><table><tr><th>股票名稱</th><th>持股比例</th></tr>"+rows+"<tr><td>合計</td><td>60%</td></tr></table>"
            holdings,month=parse_holdings(BeautifulSoup(html,"html.parser"))
            self.assertEqual(len(holdings),count)
            self.assertEqual(month,"2026-10")
            self.assertEqual(sum(h["weight"] for h in holdings),count*2)
    def test_empty(self):
        self.assertIsNone(summarize({"holdings":[]},{},{})["contribution"])
    def test_bad_quote(self):
        self.assertIsNone(number("-"))
        self.assertIsNone(number("nan"))
if __name__=="__main__":unittest.main()
