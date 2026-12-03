import sys
import types
import unittest

from freecad_plm_addon import config


class FakeParams:
    def __init__(self):
        self.strings = {}
        self.ints = {}

    def GetString(self, name, default):
        return self.strings.get(name, default)

    def SetString(self, name, value):
        self.strings[name] = value

    def GetInt(self, name, default):
        return self.ints.get(name, default)

    def SetInt(self, name, value):
        self.ints[name] = value


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.params = FakeParams()
        sys.modules["FreeCAD"] = types.SimpleNamespace(ParamGet=lambda _path: self.params)

    def tearDown(self):
        sys.modules.pop("FreeCAD", None)

    def test_default_workspace_root_stays_unchanged(self):
        self.assertEqual(config.DEFAULT_WORKSPACE_ROOT, "~/FreeCAD-PLM")
        self.assertEqual(config.get_workspace_root(), "~/FreeCAD-PLM")

    def test_configured_hidden_workspace_root_is_preserved(self):
        config.set_workspace_root("/home/test/.freecad-plm")

        self.assertEqual(
            config.get_workspace_root(),
            "/home/test/.freecad-plm",
        )

    def test_cache_defaults_are_minimums(self):
        self.assertEqual(config.get_cache_max_fcstd_files(), 20)
        self.assertEqual(config.get_cache_max_projects(), 5)
        self.assertEqual(config.get_cache_max_revisions_per_project(), 5)

    def test_cache_values_below_minimum_are_clamped(self):
        self.params.ints["cache_max_fcstd_files"] = 1
        self.params.ints["cache_max_projects"] = 1
        self.params.ints["cache_max_revisions_per_project"] = 1

        self.assertEqual(config.get_cache_max_fcstd_files(), 20)
        self.assertEqual(config.get_cache_max_projects(), 5)
        self.assertEqual(config.get_cache_max_revisions_per_project(), 5)

    def test_cache_setters_clamp_to_minimum(self):
        config.set_cache_max_fcstd_files(1)
        config.set_cache_max_projects(1)
        config.set_cache_max_revisions_per_project(1)

        self.assertEqual(self.params.ints["cache_max_fcstd_files"], 20)
        self.assertEqual(self.params.ints["cache_max_projects"], 5)
        self.assertEqual(self.params.ints["cache_max_revisions_per_project"], 5)

    def test_slicer_settings_round_trip(self):
        config.set_slicer_kind("orca")
        config.set_slicer_executable("/opt/OrcaSlicer/orca-slicer")
        config.set_slicer_extra_args('["--single-instance"]')

        self.assertEqual(config.get_slicer_kind(), "orca")
        self.assertEqual(
            config.get_slicer_executable(), "/opt/OrcaSlicer/orca-slicer"
        )
        self.assertEqual(config.get_slicer_extra_args(), '["--single-instance"]')


if __name__ == "__main__":
    unittest.main()
