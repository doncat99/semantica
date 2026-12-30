"""Validate the relocated installed artifact with offline OCR and fresh workers."""
import json
import mimetypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile
from importlib.metadata import version, distributions

root = Path(sys.argv[1]).resolve()
destination = Path(sys.argv[2]).resolve()
release = json.loads((root / "release.json").read_text())
profile = release.get("accelerationProfile", "cpu")
# Docling reads model settings during imports, before the first conversion.
default_device = "cuda" if profile == "cuda" else "auto" if sys.platform == "darwin" else "cpu"
os.environ.update(DOCLING_ARTIFACTS_PATH=str(root / "models"), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                  DOCLING_DEVICE=os.environ.get("DOCLING_DEVICE", default_device), ORT_DISABLE_TELEMETRY="1")

# Qualify the installed parser with the same denied host MIME reads as a sandbox.
host_mime_files = frozenset(mimetypes.knownfiles)
def deny_host_mime_reads(event, args):
    if event == "open" and args[0] in host_mime_files:
        raise PermissionError(1, "Operation not permitted", args[0])
sys.addaudithook(deny_host_mime_reads)
from semantica.parse.docling_parser import DOCLING_AVAILABLE, DOCLING_IMPORT_ERROR
assert DOCLING_AVAILABLE, DOCLING_IMPORT_ERROR

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from openpyxl import Workbook
from semantica.bundle import (verify_bundle_inventory, parser_dependency_files,
    parser_console_script_files, document_parser_digest, acceleration_inventory,
    validate_acceleration_profile, validate_macos_headless_runtime, worker_test_suite_paths)
from semantica.source import parse_source, UnsupportedSourceFormatError
from semantica.project_document_quality import assess_document_quality

# The relocated tree is the exact release input. Apply the platform-specific
# App Store gate here too, so a copied or repackaged bundle cannot bypass the
# headless-runtime qualification performed during assembly.
validate_macos_headless_runtime(root)
assert not worker_test_suite_paths(root), "test-only payload survived native worker assembly"


manifest = json.loads((root / "manifest.json").read_text())
capabilities = acceleration_inventory()
if sys.platform == "darwin":
    assert capabilities["torch"]["mpsBuilt"], "macOS Torch must retain MPS support"
import torch
from torch.utils._pytree import tree_leaves
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.utils.accelerator_utils import decide_device
selected_device = decide_device(AcceleratorOptions().device)
accelerator_forward_modules = set()
accelerator_forward_calls = 0
table_forward_calls = 0


def record_model_device(module, inputs):
    global accelerator_forward_calls, table_forward_calls
    if type(module).__module__.startswith("docling_ibm_models.tableformer"):
        table_forward_calls += 1
    if any(isinstance(value, torch.Tensor) and value.device.type in {"cuda", "mps"}
           for value in tree_leaves(inputs)):
        accelerator_forward_calls += 1
        if len(accelerator_forward_modules) < 64:
            accelerator_forward_modules.add(type(module).__module__ + "." + type(module).__qualname__)

validate_acceleration_profile(profile, capabilities, release["packages"])
if profile == "directml":
    from omegaconf import OmegaConf
    from rapidocr.inference_engine.onnxruntime.main import OrtInferSession
    from onnxruntime import ExecutionMode
    options = OrtInferSession._init_sess_opts(OmegaConf.create({
        "use_dml": True, "enable_cpu_mem_arena": False,
        "intra_op_num_threads": 1, "inter_op_num_threads": 1,
    }))
    assert not options.enable_mem_pattern, "RapidOCR DirectML session fix is missing"
    assert options.execution_mode == ExecutionMode.ORT_SEQUENTIAL
parser_files = parser_dependency_files(root)
assert document_parser_digest(manifest["files"], parser_files, parser_console_script_files(root)) == manifest["documentParserDigest"]
assert Path(sys.executable).is_relative_to(root)
assert "semantica" in str(parse_source.__code__.co_filename)
assert Path(parse_source.__code__.co_filename).is_relative_to(root)
selected_packages = dict(release["packages"])
for package in ("docling", "docling-slim", "docling-ibm-models"):
    assert version(package) == selected_packages[package], package
assert not any("pdfium" in name.lower() for name in selected_packages)
assert not any("pdfium" in dist.metadata["Name"].lower() for dist in distributions())
# Exercise the image operations used by TableFormer and RapidOCR after relocation.
import cv2
import numpy as np
from docling_ibm_models.tableformer.data_management import functional as table_images
from docling_ibm_models.tableformer.data_management.tf_predictor import TFPredictor
pixels = np.full((16, 24, 3), 127, dtype=np.uint8)
assert table_images.resize(pixels, (8, 12)).shape[:2] == (8, 12)
ok, encoded = cv2.imencode('.png', pixels)
assert ok and np.array_equal(cv2.imdecode(encoded, cv2.IMREAD_COLOR), pixels)
assert cv2.dilate(np.ones((3, 3), dtype=np.uint8), None).shape == (3, 3)
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.models.stages.code_formula.native_formula import transcribe_native_fraction
assert "do_native_formula_enrichment" in PdfPipelineOptions.model_fields
assert transcribe_native_fraction([]) is None
from docling_core.types.doc import BoundingBox
from docling_core.types.doc.page import BoundingRectangle, TextCell
formula_cells = [TextCell(index=index, text=text, orig=text, from_ocr=False,
    rect=BoundingRectangle.from_bounding_box(BoundingBox(l=left, t=top, r=right, b=bottom)))
    for index, (text, left, top, right, bottom) in enumerate([
        ("Exposure", 43, 4, 78, 11), ("USD", 81, 4, 104, 11),
        ("________________", 40, 7, 110, 14),
        ("PPP", 43, 16, 57, 23), ("GDP", 60, 16, 78, 23)])]
assert transcribe_native_fraction(formula_cells) == r"\frac{\text{Exposure USD}}{\text{PPP GDP}}"
formula_cells[0].from_ocr = True
assert transcribe_native_fraction(formula_cells) is None
assert assess_document_quality("", {"document": {"texts": [{"label": "formula", "text": r"& \quad"}]}})["status"] == "needs_review"


def invoke(module, request):
    process = subprocess.run([sys.executable, "-I", "-B", "-m", module], input=json.dumps(request) + "\n",
                             text=True, capture_output=True, timeout=180)
    assert process.returncode == 0, (process.returncode, process.stdout[-8000:], process.stderr[-8000:])
    response = json.loads(process.stdout.splitlines()[-1])
    assert response["ok"], response
    return response["result"]


with tempfile.TemporaryDirectory(prefix="semantica-native-acceptance-") as directory:
    scratch = Path(directory)
    from fastapi.testclient import TestClient
    from semantica.explorer.app import create_app
    from semantica.explorer.session import GraphSession
    explorer_graph = scratch / "explorer.json"
    explorer_graph.write_text(json.dumps({"entities": [{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Beta"}],
        "relations": [{"id": "r", "source_entity_id": "a", "target_entity_id": "b", "type": "supports"}]}))
    os.environ["SEMANTICA_API_KEY"] = "native-acceptance"
    with TestClient(create_app(session=GraphSession.from_file(str(explorer_graph)))) as client:
        index = client.get("/")
        assert index.status_code == 200 and "/assets/" in index.text, "complete native Explorer UI is missing"
        stats = client.get("/api/graph/stats", headers={"X-API-Key": "native-acceptance"}).json()
        assert stats["node_count"] == 2 and stats["edge_count"] == 1, stats
    document = Document()
    document.add_paragraph("\u5317\u4eac\u5927\u5b66\u7814\u7a76\u62a5\u544a 73")
    document.save(scratch / "native.docx")
    picture = Image.new("RGB", (1600, 900), "white")
    ImageDraw.Draw(picture).text((100, 160), "\u5317\u4eac\u5927\u5b66\u7814\u7a76\u62a5\u544a 73", fill="black",
        font=ImageFont.truetype(str(root / "models/RapidOcr/fonts/FZYTK.TTF"), 70))
    picture.save(scratch / "scan.pdf", resolution=150)
    picture.save(scratch / "scan.png")
    # A text-only scan never exercises TableFormer's decoder. Require a real
    # multi-row table through the native parser, not just a successful import.
    table_picture = Image.new("RGB", (1600, 1100), "white")
    table_draw = ImageDraw.Draw(table_picture)
    table_font = ImageFont.truetype(str(root / "models/RapidOcr/fonts/FZYTK.TTF"), 40)
    table_rows = [["Metric", "2024", "2025"], ["Revenue", "1200", "1500"],
                  ["Cost", "700", "850"], ["Profit", "500", "650"]]
    for row, values in enumerate(table_rows):
        for column, value in enumerate(values):
            x, y = 140 + column * 440, 260 + row * 140
            table_draw.rectangle((x, y, x + 440, y + 140), outline="black", width=3)
            table_draw.text((x + 25, y + 45), value, font=table_font, fill="black")
    table_picture.save(scratch / "financial-table.pdf", resolution=150)
    slides = Presentation()
    slides.slides.add_slide(slides.slide_layouts[5]).shapes.title.text = "Knowledge Evidence 73"
    slides.save(scratch / "slides.pptx")
    workbook = Workbook()
    workbook.active.append(["Knowledge Evidence", 73])
    workbook.save(scratch / "sheet.xlsx")
    (scratch / "page.html").write_text('<html><body><h1>Knowledge Evidence 73</h1></body></html>', encoding="utf-8")
    (scratch / "table.csv").write_text('name,value\nKnowledge Evidence,73\n', encoding="utf-8")
    (scratch / "article.xml").write_text('<?xml version="1.0"?><!DOCTYPE article PUBLIC "-//NLM//DTD JATS (Z39.96) Journal Publishing DTD v1.3 20210610//EN" "JATS-journalpublishing1-3.dtd"><article><front><article-meta><title-group><article-title>Knowledge Evidence 73</article-title></title-group></article-meta></front><body><sec><title>Evidence</title><p>Knowledge Evidence 73</p></sec></body></article>', encoding="utf-8")
    parsed = []
    # Observe real Docling model execution, rather than a standalone GPU probe.
    device_hook = torch.nn.modules.module.register_module_forward_pre_hook(record_model_device)
    for name, mime, force, expected in [
        ("native.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", False, "\u5317\u4eac\u5927\u5b66"),
        ("scan.pdf", "application/pdf", True, "\u5317\u4eac\u5927\u5b66"),
        ("scan.png", "image/png", True, "\u5317\u4eac\u5927\u5b66"),
        ("slides.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation", False, "Knowledge Evidence"),
        ("sheet.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", False, "Knowledge Evidence"),
        ("page.html", "text/html", False, "Knowledge Evidence"),
        ("table.csv", "text/csv", False, "Knowledge Evidence"),
        ("article.xml", "application/xml", False, "Knowledge Evidence"),
    ]:
        result = parse_source(scratch / name, name=name, mime_type=mime, force_ocr=force)
        assert expected in result.text and "73" in result.text, result.text
        assert result.document["document"]
        assert all(key not in result.document for key in ("doctags", "plain_text", "flat_odf"))
        assert result.document["quality"]["status"] == "passed", result.document["quality"]
        if force:
            assert result.origin == "ocr"
        parsed.append({"name": name, "origin": result.origin, "textLength": len(result.text)})
    table_calls_before = table_forward_calls
    table_result = parse_source(scratch / "financial-table.pdf", name="financial-table.pdf",
                                mime_type="application/pdf", force_ocr=True)
    table_document = table_result.document["document"]
    tables = table_document.get("tables", [])
    assert tables, "TableFormer produced no structured table"
    cells = [cell["text"] for table in tables for cell in table["data"]["table_cells"]]
    assert all(value in cells for value in ("Revenue", "1200", "1500", "Cost", "700", "850", "Profit", "500", "650")), cells
    assert any(table["data"]["num_rows"] >= 4 and table["data"]["num_cols"] >= 3 for table in tables), tables
    assert table_forward_calls > table_calls_before, "structured table bypassed TableFormer inference"
    parsed.append({"name": "financial-table.pdf", "origin": table_result.origin,
                   "tables": len(tables), "cells": cells,
                   "tableForwardCalls": table_forward_calls - table_calls_before})
    device_hook.remove()
    if selected_device in {"cuda", "mps"}:
        assert accelerator_forward_calls > 0, f"Docling parsed fixtures without observed {selected_device} model inference"
    for name, mime in [("legacy.doc", "application/msword"), ("legacy.wpd", "application/vnd.wordperfect")]:
        (scratch / name).write_bytes(b"legacy")
        try:
            parse_source(scratch / name, name=name, mime_type=mime, force_ocr=False)
        except UnsupportedSourceFormatError as error:
            assert "office-runtime-unavailable" in str(error), error
        else:
            raise AssertionError("legacy input unexpectedly succeeded without Office capability")
    source = scratch / "source.txt"
    source.write_text("Ada Lovelace designed the Analytical Engine.")
    epub = scratch / "book.epub"
    with ZipFile(epub, "w") as archive:
        archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        archive.writestr("OEBPS/content.opf", '<package><manifest><item id="chapter" href="chapter.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="chapter"/></spine></package>')
        archive.writestr("OEBPS/chapter.xhtml", "<html><body>Ada Lovelace designed the Analytical Engine.</body></html>")
    from semantica.source import source_content_revision
    sources = [{"filePath": str(path), "sourceId": f"source-{index}", "name": path.name, "materialRevision": source_content_revision(path), "mimeType": mime}
        for index, (path, mime) in enumerate([(source, "text/plain"), (epub, "application/epub+zip")])]
    parsed_sources = []
    for item in sources:
        result = invoke("semantica.semantic_worker", {"protocol": "semantica.semantic-worker.v1", "id": "native-parse", "method": "parse_source", "params": {
            "source": item, "outputDir": str(scratch / "parsed"), "forceOcr": False, "documentProcessing": {"mode": "local"}}})
        parsed_sources.append({key: result[key] for key in ("sourceId", "artifactPath", "artifactDigest", "representationRevision", "readerIndexPath", "readerIndexDigest")})
    source.unlink()
    epub.unlink()
    built = invoke("semantica.semantic_worker", {"protocol": "semantica.semantic-worker.v1", "id": "native-build", "method": "build_semantic_artifacts", "params": {
        "projectId": "native", "inputRevision": "sha256:" + "1" * 64, "outputDir": str(scratch / "output"),
        "nativeCacheDir": str(scratch / "native-cache"), "nativeStoreDir": str(scratch / "native-store"),
        "organizationReports": {"baseUrl": "http://127.0.0.1:9021/v1/products/semantic-organization",
            "authorizationEnv": "OPENAI_API_KEY", "recipeDigest": "sha256:" + "1" * 64},
        "recipe": {"id": "deterministic", "version": "1", "forceOcrSourceIds": []},
        "sources": [{key: value for key, value in item.items() if key != "filePath"} for item in sources],
        "parsedSources": parsed_sources, "documentProcessing": {"mode": "local"},
        "release": {key: manifest[key] for key in ("artifactDigest", "schemaDigest", "mediaTypes")},
        "relays": {key: {"authorizationEnv": "OPENAI_API_KEY", "baseUrl": "http://127.0.0.1:9021/v1/" + endpoint, "modelId": "nvidia/llama-nemotron-embed-vl-1b-v2:free", "capability": capability, "receipts": "required",
            **({"contextWindowTokens": 500000, "maxOutputTokens": 393216} if key == "model" else {})}
            for key, endpoint, capability in [("model", "chat/completions", "knowledge.publication.generate"), ("embedding", "embeddings", "knowledge.publication.embed")]}}})
    assert built["publication"]["state"] == "pending", built
    assert built["publication"]["source_count"] == len(sources)
    assert built["semanticStore"]["project"] == "native"
    assert built["semanticStore"]["generation"] == built["publication"]["generation"]
    assert set(built["nativeIndexes"]) == {"keyword"}, built["nativeIndexes"]
    assert "artifacts" not in built and "semanticGraph" not in built
    assert not (scratch / "output/semantic-graph.json").exists()
    assert not (scratch / "output/snapshot.json").exists()
    pending = subprocess.run([sys.executable, "-I", "-B", "-m", "semantica.semantic_query_worker"],
        input=json.dumps({"id": "pending", "method": "acquire_store",
            "params": {"semanticStore": built["semanticStore"]}}) + "\n",
        text=True, capture_output=True, timeout=30, check=True)
    rejected = json.loads(pending.stdout.splitlines()[-1])
    assert not rejected["ok"], rejected
    assert rejected["error"]["type"] == "QueryError" and "not ready" in rejected["error"]["message"].lower(), rejected
    assert assess_document_quality("Broken \ufffd\ufffd mapping", {})["status"] == "needs_review"
    model_result = scratch / "model-acceptance.json"
    subprocess.run([sys.executable, "-I", "-B",
        str(Path(__file__).with_name("semantic_worker_model_acceptance.py")),
        str(root), str(model_result)], check=True, timeout=240)
    extraction_result = scratch / "extraction-acceptance.json"
    subprocess.run([sys.executable, "-I", "-B",
        str(Path(__file__).with_name("semantic_worker_extraction_acceptance.py")),
        str(extraction_result)], check=True, timeout=240)
    verify_bundle_inventory(root, manifest)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps({"artifactDigest": manifest["artifactDigest"], "schemaDigest": manifest["schemaDigest"],
        "parsers": parsed, "pendingPublicationRejected": True, "documentQualityAdmission": True,
        "representationRevisions": True, "postRunInventoryVerified": True, "deterministicProtocolOnly": False,
        "modelPathAcceptance": json.loads(model_result.read_text()),
        "extractionRecoveryAcceptance": json.loads(extraction_result.read_text()),
        "accelerationProfile": profile,
        "accelerationCapabilities": capabilities,
        "qualificationStatus": "passed" if accelerator_forward_calls > 0 or profile != "cuda" else "package-only",
        "accelerationValidation": {"device": selected_device,
            "gpuInferenceValidated": accelerator_forward_calls > 0,
            "acceleratorForwardCalls": accelerator_forward_calls,
            "acceleratorForwardModules": sorted(accelerator_forward_modules)},
        "nativeExplorer": {"completeUi": True, "nodes": 2, "edges": 1},
        "parserDependencyClosureVerified": True, "parserDependencyFiles": len(parser_files)}, indent=2) + "\n")
