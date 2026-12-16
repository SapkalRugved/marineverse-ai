"""Offline scope and verified-port preparation regressions (synthetic test inputs)."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from backend.marine_data.platform.pipeline import run
from backend.marine_data.platform.wpi import URL
from scripts.operations.load_verified_wpi import prepare
from scripts.operations.objective2_readiness import inspect, MVP_DATASETS


class ScopeTests(unittest.TestCase):
    def publish(self, root):
        path = root / "test.csv"
        with path.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["World Port Index Number", "Main Port Name", "Country Code",
                             "Latitude", "Longitude"])
            writer.writerow(["123.0", "TEST ONLY", "", "-33.8", "151.2"])
            writer.writerow(["123", "DUPLICATE TEST", "", "-33.8", "151.2"])
        return run("ports", path, root=root, source_url=URL, coverage="Synthetic test only")

    def test_verified_wpi_preparation_preserves_origin_and_null(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.publish(root)
            records = prepare(root)
            self.assertEqual(len(records), 1)
            record = records[0]
            self.assertEqual(record.source, "nga-world-port-index")
            self.assertEqual(record.source_id, "123")
            self.assertEqual(record.longitude, 151.2)
            self.assertIsNone(record.country)
            self.assertTrue(inspect(root)["published_marts"]["ports"]["published"])

    def test_corrupted_silver_blocks_load(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = self.publish(root)
            path = root / "silver" / "ports" / report["release"] / "records.jsonl"
            path.write_text("corrupt")
            with self.assertRaises(ValueError):
                prepare(root)

    def test_invalid_receipt_does_not_count_as_published(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = self.publish(root)
            report["status"] = "failed"
            (root / "catalog/ports/current.json").write_text(json.dumps(report))
            self.assertFalse(inspect(root)["published_marts"]["ports"]["published"])

    def test_optional_layers_do_not_block_core_presence_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.publish(root)
            original = json.loads((root / "catalog/ports/current.json").read_text())
            # Presence-only test: copies fake receipts and products, not evidence.
            for dataset in MVP_DATASETS:
                if dataset == "ports":
                    continue
                receipt = json.loads(json.dumps(original))
                receipt["dataset"] = dataset
                for mart, product in receipt["products"].items():
                    path = root / "gold" / dataset / receipt["release"] / f"{mart}.jsonl"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("{}\n")
                    product["path"] = str(path.relative_to(root))
                pointer = root / "catalog" / dataset / "current.json"
                pointer.parent.mkdir(parents=True)
                pointer.write_text(json.dumps(receipt))
            result = inspect(root)
            self.assertTrue(result["mvp_dataset_marts_published"])
            self.assertEqual(result["missing_mvp_dataset_marts"], [])
            self.assertFalse(result["all_dataset_marts_published"])


if __name__ == "__main__":
    unittest.main()
