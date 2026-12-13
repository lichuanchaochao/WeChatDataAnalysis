from __future__ import annotations

import unittest

from wechat_decrypt_tool.routers.biz import _filter_and_paginate_biz_list


class BizListFilterAndPaginateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = [
            {"username": "gh_pay", "name": "微信支付", "type": 1, "last_time": 500},
            {"username": "gh_news", "name": "科技早报", "type": 0, "last_time": 400},
            {"username": "gh_bank", "name": "招商银行服务号", "type": 1, "last_time": 300},
            {"username": "gh_corp", "name": "企业通知", "type": 2, "last_time": 200},
            {"username": "other_01", "name": "其他号", "type": 3, "last_time": 100},
        ]

    def test_type_counts_and_filter(self) -> None:
        res_all = _filter_and_paginate_biz_list(self.sample)
        self.assertEqual(res_all["total"], 5)
        self.assertEqual(res_all["typeCounts"], {"all": 5, "0": 1, "1": 2, "2": 1, "other": 1})
        self.assertFalse(res_all["hasMore"])

        res_svc = _filter_and_paginate_biz_list(self.sample, biz_type="service")
        self.assertEqual(res_svc["total"], 2)
        self.assertEqual([x["username"] for x in res_svc["data"]], ["gh_pay", "gh_bank"])

        res_sub = _filter_and_paginate_biz_list(self.sample, biz_type="0")
        self.assertEqual([x["username"] for x in res_sub["data"]], ["gh_news"])

        res_other = _filter_and_paginate_biz_list(self.sample, biz_type="other")
        self.assertEqual([x["username"] for x in res_other["data"]], ["other_01"])

    def test_keyword_and_pagination(self) -> None:
        res_q = _filter_and_paginate_biz_list(self.sample, q="银行")
        self.assertEqual(res_q["total"], 1)
        self.assertEqual(res_q["data"][0]["username"], "gh_bank")
        self.assertEqual(res_q["typeCounts"]["all"], 1)

        page1 = _filter_and_paginate_biz_list(self.sample, offset=0, limit=2)
        self.assertEqual(len(page1["data"]), 2)
        self.assertTrue(page1["hasMore"])
        self.assertEqual(page1["nextOffset"], 2)

        page3 = _filter_and_paginate_biz_list(self.sample, offset=4, limit=2)
        self.assertEqual(len(page3["data"]), 1)
        self.assertFalse(page3["hasMore"])
        self.assertEqual(page3["nextOffset"], 5)


if __name__ == "__main__":
    unittest.main()
