"""Model chains: declared in config.toml, saved in settings.json, and only known models get in."""
import unittest

from _env import set_up

set_up()

from routines_core import chains, config, engines  # noqa: E402


class Chains(unittest.TestCase):
    def setUp(self):
        config.TABLES["chains"] = {"video": {"label": "Video"}}
        config.TABLES["chain_models"] = {"p/m": {"label": "M", "levels": ["high"]}}
        self.addCleanup(lambda: [config.TABLES.pop(k, None) for k in ("chains", "chain_models")])
        self.addCleanup(engines._settings_file().unlink, missing_ok=True)

    def test_save_keeps_order_and_refuses_unknown_entries(self):
        chains.save({"video": ["p/m#high", "p/m"]})
        self.assertEqual(chains.page()["categories"][0]["entries"], ["p/m#high", "p/m"])
        for bad in ({"video": ["--help"]}, {"video": ["p/m#max"]}, {"other": []}):
            with self.assertRaises(ValueError):
                chains.save(bad)
