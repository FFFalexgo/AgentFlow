"""Stage order. Stage 1 is one step: validated extraction results -> candidate profiles."""

from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from .induction.profiling import profile_inputs
from .persistence import PROFILES_FILE, BUILD_MANIFEST_FILE, load_input, write_outputs
from ..schemas.ontology.build import BuildManifest, ManifestInput, ProfilesFile


def run_profile(inputs: list[str], out: Path, command: list[str]) -> ProfilesFile:
    """Profile the inputs into a new directory OUT. Raises FileExistsError before reading anything when OUT exists."""
    if out.exists():
        raise FileExistsError(f"{out} already exists; choose a new output directory")
    loaded = [load_input(spec) for spec in inputs]
    profiles, candidates, findings = profile_inputs(loaded)
    artifact = ProfilesFile(inputs=profiles, candidates=candidates, findings=findings)
    by_id = {i.input_id: i for i in loaded}
    manifest = BuildManifest(
        stage="profile", created_at=datetime.now(UTC).isoformat(timespec="seconds"), command=command,
        inputs=[
            ManifestInput(input_id=p.input_id, path=by_id[p.input_id].path, schema_version=p.schema_version, files_read=p.files_read)
            for p in profiles
        ],
        outputs=[PROFILES_FILE, BUILD_MANIFEST_FILE],
        candidate_counts=dict(sorted(Counter(c.kind for c in candidates).items())),
        finding_counts=dict(sorted(Counter(f"{f.severity}:{f.code}" for f in findings).items())),
    )
    write_outputs(out, artifact, manifest)
    return artifact
