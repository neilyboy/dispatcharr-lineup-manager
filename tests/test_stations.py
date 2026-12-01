import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lineup_manager.stations import parse_station_name


class StationParserTests(unittest.TestCase):
    def test_state_market_pipe_format(self):
        row = parse_station_name("IL | Springfield | ABC 20 WICS")
        self.assertEqual(row["state"], "IL")
        self.assertEqual(row["city"], "Springfield")
        self.assertEqual(row["call"], "WICS")
        self.assertEqual(row["network"], "ABC")
        self.assertEqual(row["channel"], "20")
        self.assertEqual(row["station_key"], "call:wics")

    def test_call_city_format_uses_same_station_key(self):
        row = parse_station_name("US ABC 20 (WICS) Springfield")
        self.assertEqual(row["call"], "WICS")
        self.assertEqual(row["channel"], "20")
        self.assertEqual(row["station_key"], "call:wics")

    def test_bracket_provider_format(self):
        row = parse_station_name("[US| Example Provider] [Springfield_IL] ABC-WICS")
        self.assertEqual(row["state"], "IL")
        self.assertEqual(row["city"], "Springfield")
        self.assertEqual(row["call"], "WICS")

    def test_subchannel_suffix_is_part_of_identity(self):
        main = parse_station_name("TN-VA | Tri-Cities | CBS WJHL")
        sub = parse_station_name("TN-VA | Tri-Cities | ABC WJHL-D2")
        self.assertNotEqual(main["station_key"], sub["station_key"])

    def test_inline_market_format(self):
        row = parse_station_name("TX | Beaumont CBS 6 KFDM")
        self.assertEqual(row["state"], "TX")
        self.assertEqual(row["city"], "Beaumont")
        self.assertEqual(row["call"], "KFDM")
        self.assertEqual(row["channel"], "6")


class NationalTests(unittest.TestCase):
    def test_dash_market_format(self):
        row = parse_station_name("US : CBS - IL - PEORIA (WMBD)")
        self.assertEqual((row["state"], row["city"], row["call"], row["network"]), ("IL", "Peoria", "WMBD", "CBS"))
        self.assertEqual(row["station_key"], parse_station_name("IL | Peoria | CBS WMBD")["station_key"])

    def test_fuzzy_merge_keys(self):
        from lineup_manager.lineup import name_key, station_merge_key
        self.assertEqual(name_key("CA: DAYSTAR TV"), name_key("Daystar"))
        self.assertEqual(name_key("US: National Geographic West"), name_key("Nat Geo West"))
        self.assertEqual(name_key("A&E HD"), name_key("US: A and E"))
        self.assertNotEqual(name_key("Nat Geo West"), name_key("Nat Geo"))
        self.assertEqual(station_merge_key("US : CBS - IL - PEORIA (WMBD)"), station_merge_key("US CBS 31 (WMBD) Peoria"))

    def test_names_feeds_and_quality(self):
        from lineup_manager.lineup import name_key, quality
        self.assertEqual(name_key("US: AMC ᶠʰᵈ"), name_key("AMC"))
        self.assertEqual(name_key("ESPN\u200b"), name_key("ESPN"))
        self.assertEqual(name_key("HBO East"), name_key("HBO"))
        self.assertEqual(name_key("HBO (East) HD"), name_key("HBO"))
        self.assertNotEqual(name_key("HBO (West)"), name_key("HBO"))
        self.assertEqual(name_key("HBO (Pacific)"), name_key("HBO West"))
        self.assertEqual([quality(n) for n in ("A ᶠʰᵈ", "A HD", "A 4K", "A SD", "A")], [2, 1, 3, -1, 0])

    def test_english_networks_only(self):
        from lineup_manager.stations import ENGLISH_NETWORKS, network_for
        self.assertIn(network_for("TX | Austin | CBS KEYE"), ENGLISH_NETWORKS)
        self.assertNotIn(network_for("Austin | Univision 62 KAKW"), ENGLISH_NETWORKS)

    def test_display_name_matches_live_tv_parser(self):
        from lineup_manager.stations import display_name
        self.assertEqual(display_name({"city": "Peoria", "network": "CBS", "call": "WMBD", "channel": "31"}), "Peoria: CBS 31 WMBD")


if __name__ == "__main__":
    unittest.main()


class ForeignNameTest(unittest.TestCase):
    def test_country_names_lead_group(self):
        from lineup_manager.lineup import Curator
        c = Curator({"countries": "US|USA|UK|GB", "groups": []})
        for g in ("Australia | Bar TV", "Brazil Locals", "India - \u092d\u093e\u0930\u0924", "Turkey", "EX-YU General", "CANADIAN TV", "Philippine", "AUSTRALIAN TV", "CAR | Sports", "IRE| GAA (Live)", "Dominican Republic"):
            self.assertTrue(c.foreign(g, group=True), g)
        for g in ("Christmas | 2026", "24/7 Comedy", "OnePlay | Anime", "INTERNET RADIO", "UK FA CUP", "USA AHL", "Latest Movies"):
            self.assertFalse(c.foreign(g, group=True), g)
        self.assertFalse(Curator({"countries": "US|CA", "groups": []}).foreign("Canada | Movies", group=True))

