import unittest

from app.overlay_layouts import (effective_layout, layout_snapshot, preset_values,
                                 resolution_key)


class ResolutionLayoutTests(unittest.TestCase):
    def test_resolution_key_uses_client_size_not_desktop_origin(self):
        self.assertEqual(resolution_key(1920, 1080), "1920x1080")
        self.assertIsNone(resolution_key(0, 1080))

    def test_presets_anchor_to_expected_edges(self):
        right = preset_values("bottom_right", 0.4)
        self.assertEqual(right["x_frac"], 0.6)
        self.assertEqual(right["y_frac"], 0.98)
        self.assertEqual(right["width_frac"], 0.4)
        left = preset_values("top_left", 0.4)
        self.assertEqual(left["x_frac"], 0.01)
        self.assertEqual(left["y_frac"], 0.32)

    def test_saved_custom_layout_applies_only_to_matching_resolution(self):
        cfg = {
            "x_frac": 0.01, "y_frac": 0.52, "width_frac": 0.38,
            "position_preset": "custom",
            "layouts": {"1920x1080": {
                "position_preset": "custom", "x_frac": 0.25,
                "y_frac": 0.75, "width_frac": 0.5,
            }},
        }
        matching = effective_layout(cfg, 1920, 1080)
        other = effective_layout(cfg, 2560, 1440)
        self.assertEqual((matching["x_frac"], matching["y_frac"], matching["width_frac"]),
                         (0.25, 0.75, 0.5))
        self.assertEqual((other["x_frac"], other["y_frac"], other["width_frac"]),
                         (0.01, 0.52, 0.38))

    def test_saved_preset_is_resolved_for_that_resolution(self):
        cfg = {
            "x_frac": 0.22, "y_frac": 0.66, "width_frac": 0.3,
            "position_preset": "custom",
            "layouts": {"1280x720": {
                "position_preset": "top_right", "width_frac": 0.4,
            }},
        }
        layout = effective_layout(cfg, 1280, 720)
        self.assertEqual(layout["position_preset"], "top_right")
        self.assertAlmostEqual(layout["x_frac"], 0.6)
        self.assertAlmostEqual(layout["y_frac"], 0.32)
        self.assertAlmostEqual(layout["width_frac"], 0.4)

    def test_layout_values_are_clamped_and_non_finite_values_rejected(self):
        cfg = {"x_frac": float("nan"), "y_frac": 4, "width_frac": -2,
               "position_preset": "not-a-preset"}
        layout = effective_layout(cfg, 1920, 1080)
        self.assertEqual(layout["x_frac"], 0.01)
        self.assertEqual(layout["y_frac"], 1.0)
        self.assertEqual(layout["width_frac"], 0.05)
        self.assertEqual(layout["position_preset"], "custom")

    def test_snapshot_persists_only_layout_settings(self):
        snapshot = layout_snapshot({
            "position_preset": "custom", "x_frac": 0.2, "y_frac": 0.7,
            "width_frac": 0.4, "font_size": 22, "layouts": {"bad": {}},
        })
        self.assertEqual(snapshot, {
            "position_preset": "custom", "width_frac": 0.4,
            "x_frac": 0.2, "y_frac": 0.7,
        })


if __name__ == "__main__":
    unittest.main()
