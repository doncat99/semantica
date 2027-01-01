"""The native publication contract has no independent source-classification stage."""

import pytest
from pydantic import ValidationError


def test_recipe_contract_rejects_removed_classification_profile():
    from semantica.semantic_artifact_schema import RecipeRef

    recipe = RecipeRef.model_validate({"id": "model", "version": "1"})
    assert "classification_profile" not in recipe.model_fields_set
    with pytest.raises(ValidationError):
        RecipeRef.model_validate({
            "id": "model", "version": "1",
            "classificationProfile": {"id": "legacy", "version": "1", "label": "Legacy",
                "description": "removed", "dimensions": []},
        })


def test_query_protocol_has_no_classification_method():
    from semantica.semantic_query_schema import QueryWorkerRequest

    with pytest.raises(ValidationError):
        QueryWorkerRequest.model_validate({"id": "q", "method": "classification", "params": {}})


def test_publication_pipeline_has_no_source_classification_stage(tmp_path, monkeypatch):
    from semantica import semantic_publication_builder as builder
    from semantica.pipeline import ExecutionEngine
    from semantica.semantic_artifact_schema import SemanticArtifactBuildRequest
    from tests.test_semantic_artifact import _request

    source = tmp_path / "source.txt"
    source.write_text("Ada Lovelace designed the Analytical Engine.")
    request = SemanticArtifactBuildRequest.model_validate(_request(source, tmp_path / "out")["params"])
    captured = []

    class Result:
        success = True
        output = {}
        errors = []
        steps = []

    def execute(self, pipeline, *args, **kwargs):
        captured.extend(step.name for step in pipeline.steps)
        return Result()

    monkeypatch.setattr(ExecutionEngine, "execute_pipeline", execute)
    builder.build_semantic_artifacts(request)
    assert captured == [
        "prepare", "source_processing", "source_projection", "entity_resolution",
        "fact_reconciliation", "semantic_organization", "artifact_writing",
    ]
