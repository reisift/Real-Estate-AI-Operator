"""Offline example of one list in a new county. Run from the app folder."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import account_save  # noqa: E402
from lists import pack  # noqa: E402
from states.keep import output_dir  # noqa: E402


class County(unittest.TestCase):
    def test_new_county(self):
        with TemporaryDirectory() as root:
            county = Path(root) / "states" / "example" / "sample"
            county.mkdir(parents=True)
            self.assertEqual(output_dir(county), Path(root) / "output" / "example" / "sample")
            (county / "sample_fields.md").write_text(
                "## Probate\n\nTags: Example filing\n\nBoard:\n\n"
                "| Line | Column |\n|---|---|\n| Docket | Local ID |\n", encoding="utf-8")
            row = {"Lists": "Probate", "Local ID": "X01", "Decedent Name": "Example",
                   "Property Street Address": "1 Test Lane", "Property State": "FL",
                   "Property City": "Sample", "Property ZIP Code": "00000"}
            mapped = pack("Probate", row, county)
            self.assertIn("Docket: X01", mapped["board"])
            self.assertIn("Deceased: Example", mapped["board"])
            self.assertIn("Courthouse Data", mapped["tags"])
            self.assertIn("Example filing", mapped["tags"])
            crm = Mock()
            crm.custom_field_groups.return_value = [{"label": "Probate", "id": "1"}]
            crm.custom_fields.return_value = []
            crm.find_record.return_value = []
            with patch.object(account_save, "account", return_value=crm), patch.object(account_save, "_post_run") as post:
                counts = account_save.save_rows([row], county, commit=False)
                self.assertEqual(counts, {"created": 1, "updated": 0, "failed": 0})
                crm.add_property.assert_called_once()
                self.assertFalse(crm.add_property.call_args.kwargs["commit"])
                self.assertIn("Docket: X01", crm.add_property.call_args.kwargs["notes"])
                self.assertTrue(all(call.kwargs.get("commit") is not True for call in crm.mock_calls))
                post.assert_not_called()
