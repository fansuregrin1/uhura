#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""译文校验测试：术语规则 + 漏译检测。"""
from uhura.validate import ALLOW_EN_WORDS, check_terms


class TestTermRules:
    """术语规则。"""

    def test_lieutenant_wrong(self):
        pairs = [("上尉，接通5号殖民地。", "Lieutenant, raise Colony 5.")]
        issues = check_terms(pairs)
        assert len(issues) == 1
        assert "中尉" in issues[0][3]

    def test_lieutenant_correct(self):
        pairs = [("中尉，接通5号殖民地。", "Lieutenant, raise Colony 5.")]
        assert check_terms(pairs) == []

    def test_energy_pile_wrong(self):
        pairs = [("能量堆护盾受损。", "The energy pile shield is damaged.")]
        assert len(check_terms(pairs)) >= 1

    def test_energy_pile_correct(self):
        pairs = [("能源反应堆的防护罩受损。",
                  "The energy pile shield is damaged.")]
        assert check_terms(pairs) == []

    def test_shield_wrong(self):
        pairs = [("整个护盾都没了。", "The whole shield is gone.")]
        assert len(check_terms(pairs)) >= 1

    def test_phaser_laser(self):
        pairs = [("所有激光枪都消失了。",
                  "All phaser weapons have disappeared.")]
        assert len(check_terms(pairs)) >= 1

    def test_quarters_residence(self):
        pairs = [("带他去住处。", "Show him to his quarters.")]
        assert len(check_terms(pairs)) >= 1

    def test_quarters_correct(self):
        pairs = [("带他去舱房。", "Show him to his quarters.")]
        assert check_terms(pairs) == []

    def test_enterprise_wrong(self):
        pairs = [("这是星舰企业号的航行。",
                  "These are the voyages of the Starship Enterprise.")]
        assert len(check_terms(pairs)) >= 1

    def test_enterprise_correct(self):
        pairs = [("这是星舰进取号的航行。",
                  "These are the voyages of the Starship Enterprise.")]
        assert check_terms(pairs) == []

    def test_kirk_wrong(self):
        pairs = [("我是寇克舰长。", "I'm Captain Kirk.")]
        assert len(check_terms(pairs)) >= 1

    def test_kirk_correct(self):
        pairs = [("我是柯克舰长。", "I'm Captain Kirk.")]
        assert check_terms(pairs) == []

    def test_spock_wrong(self):
        pairs = [("史巴克先生，扫描那个区域。",
                  "Mr. Spock, scan that area.")]
        assert len(check_terms(pairs)) >= 1

    def test_spock_correct(self):
        pairs = [("斯波克先生，扫描那个区域。",
                  "Mr. Spock, scan that area.")]
        assert check_terms(pairs) == []

    def test_scanners_wrong(self):
        pairs = [("扫描器显示没有异常。",
                  "Scanners show no disturbances.")]
        assert len(check_terms(pairs)) >= 1

    def test_colony_alpha(self):
        pairs = [("前往阿尔法5号殖民地。", "Head for Colony 5.")]
        assert len(check_terms(pairs)) >= 1


class TestEnglishLeak:
    """中文残留英文检测。"""

    def test_leak_detected(self):
        pairs = [("现在正 maneuver 靠近货船。",
                  "Now maneuvering to approach the cargo ship.")]
        issues = check_terms(pairs)
        assert any("maneuver" in i[3] for i in issues)

    def test_earth_leak(self):
        pairs = [("前往最近的 Earth 基地。",
                  "Proceed to the nearest Earth base.")]
        assert len(check_terms(pairs)) >= 1

    def test_earth_correct(self):
        pairs = [("前往最近的地球基地。",
                  "Proceed to the nearest Earth base.")]
        assert check_terms(pairs) == []

    def test_allowlist_words_ok(self):
        for w in ("Blah, blah, blah.", "TV", "OK", "NASA"):
            pairs = [(w, w)]
            assert check_terms(pairs) == [], f"{w} 不应报错"

    def test_allowlist_contains_expected(self):
        assert "blah" in ALLOW_EN_WORDS
        assert "hmm" in ALLOW_EN_WORDS

    def test_short_latin_not_flagged(self):
        # 3 个字母以内不算残留（如 OK / TV）
        pairs = [("好的 OK", "All right, OK.")]
        assert check_terms(pairs) == []

    def test_clean_pair(self):
        pairs = [("舰长日志，星历1533.6。",
                  "Captain's log, stardate 1533.6.")]
        assert check_terms(pairs) == []


class TestMultipleIssues:
    """多条问题。"""

    def test_index_reported(self):
        pairs = [
            ("正常的一句。", "A normal line."),
            ("我是寇克舰长。", "I'm Captain Kirk."),
            ("正常的一句。", "Another normal line."),
        ]
        issues = check_terms(pairs)
        assert len(issues) == 1
        assert issues[0][0] == 1

    def test_empty_pairs(self):
        assert check_terms([]) == []


class TestNatoAlphabet:
    """北约音标字母不应当作漏译。"""

    def test_able_baker_ok(self):
        pairs = [("转到磁带 Able 7 Baker。",
                  "Go to tape Able 7 Baker.")]
        assert check_terms(pairs) == []

    def test_victor_ok(self):
        pairs = [("Victor 二号，收到。", "Victor two, acknowledged.")]
        assert check_terms(pairs) == []

    def test_alphabet_in_allowlist(self):
        for w in ("able", "baker", "queen", "roger", "zebra"):
            assert w in ALLOW_EN_WORDS
