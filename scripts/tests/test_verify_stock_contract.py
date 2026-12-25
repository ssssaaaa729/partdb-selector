"""Public offline CLI tests; no HTTP transport or inventory writes are involved."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify_stock_contract.py"
ARCHIVE = ROOT / "docs" / "partdb-openapi-2.21.2.json"


class StockContractCliTests(unittest.TestCase):
    def run_cli(self, *args):
        # Run outside the repository so the CLI cannot depend on cwd or .env.
        with tempfile.TemporaryDirectory() as cwd:
            return subprocess.run(
                [sys.executable, "-I", str(SCRIPT), *map(str, args)],
                cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                check=False,
            )

    def test_free_form_archive_values_are_never_copied_to_output(self):
        marker = "SYNTHETIC-SECRET-NEVER-A-REAL-CREDENTIAL"
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "archive.json"
            for field in ("description", "media_type", "response_code", "amount_type", "amount_minimum"):
                document = json.loads(ARCHIVE.read_bytes())
                document["info"]["description"] = marker
                patch = document["paths"]["/api/part_lots/{id}"]["patch"]
                amount = document["components"]["schemas"]["PartLot-Write.jsonMergePatch"]["properties"]["amount"]
                if field == "media_type":
                    patch["requestBody"]["content"][marker] = {}
                elif field == "response_code":
                    patch["responses"][marker] = {}
                elif field == "amount_type":
                    amount["type"] = marker
                elif field == "amount_minimum":
                    amount["minimum"] = marker
                source.write_text(json.dumps(document), encoding="utf-8")
                with self.subTest(field=field):
                    result = self.run_cli("--openapi", source)
                    self.assertNotIn(marker, result.stdout + result.stderr)
                    self.assertEqual(result.returncode, 2 if field == "description" else 1)
                    self.assertEqual(json.loads(result.stdout)["write_gate"], "blocked")

    def test_invalid_or_nonlocal_inputs_fail_closed_without_echoing_input(self):
        documents = [b"not-json-DO-NOT-PRINT", b"\xff", b"[]", b"{}"]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "DO-NOT-PRINT.json"
            for raw in documents:
                with self.subTest(raw=raw):
                    source.write_bytes(raw)
                    result = self.run_cli("--openapi", source)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(json.loads(result.stdout), {
                        "evidence_level": "offline-openapi-only", "write_gate": "blocked",
                        "live_verification_performed": False, "error": "invalid-local-openapi",
                    })
            source.unlink()
            for value in (source, "https://DO-NOT-PRINT.invalid/docs.json",
                          "//DO-NOT-PRINT/share/docs.json", r"\\DO-NOT-PRINT\share\docs.json"):
                with self.subTest(value=value):
                    result = self.run_cli("--openapi", value)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(json.loads(result.stdout)["write_gate"], "blocked")
                    self.assertNotIn("DO-NOT-PRINT", result.stdout + result.stderr)

    def test_changed_contract_is_observed_but_never_unlocks_writes(self):
        document = json.loads(ARCHIVE.read_bytes())
        document["paths"]["/api/part_lots/{id}"]["patch"]["parameters"].append({
            "name": "If-Match", "in": "header", "schema": {"type": "string"},
        })
        del document["components"]["schemas"]["Part-Read"]["properties"]["partLots"]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "changed.json"
            source.write_text(json.dumps(document), encoding="utf-8")
            result = self.run_cli("--openapi", source)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["part_read_declares_lots"])
        self.assertEqual(report["patch_contract"]["precondition_headers"], ["if-match"])
        self.assertEqual(report["write_gate"], "blocked")
        self.assertFalse(report["live_verification_performed"])

    def test_patch_declares_absolute_amount_not_a_verified_safe_command(self):
        report = json.loads(self.run_cli().stdout)
        self.assertEqual(report["patch_contract"], {
            "media_types": ["application/merge-patch+json", "application/vnd.api+json"],
            "write_fields": ["amount", "instock_unknown", "part", "storage_location"],
            "amount_type": "number",
            "amount_minimum": 0,
            "precondition_headers": [],
            "responses": ["200", "400", "403", "404", "422"],
        })
        self.assertEqual(report["unverified_requirements"], [
            "controlled-instance", "least-privilege", "cross-entry-concurrency",
            "mode-race", "operation-linked-outcome", "durable-recovery",
        ])

    def test_archive_inventory_is_not_a_safe_write_approval(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["evidence_level"], "offline-openapi-only")
        self.assertEqual(report["write_gate"], "blocked")
        self.assertFalse(report["live_verification_performed"])
        self.assertEqual(report["archive_sha256"],
                         "cc3462c9410e9cbe68b348415ae37fde736aa110165a04e95b3dfab44aa8f0e1")
        self.assertEqual(report["lot_item_methods"], ["delete", "get", "patch"])
        self.assertEqual(report["lot_read_fields"],
                         ["id", "amount", "instock_unknown", "storage_location"])
        # PartLot-Read does NOT declare its owning part; Part-Read.partLots does.
        self.assertFalse(report["lot_read_declares_part"])
        self.assertTrue(report["part_read_declares_lots"])
        self.assertTrue(report["part_read_declares_unit"])
        self.assertEqual(report["unit_read_fields"], ["unit", "is_integer", "name", "id"])


if __name__ == "__main__":
    unittest.main()




