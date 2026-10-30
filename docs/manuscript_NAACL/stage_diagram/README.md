STAGE architecture figure
=========================

Open `STAGE_Figure1_wide.html` directly in a browser. The file contains the complete diagram, styles, and vanilla JavaScript. It needs no server, package installation, remote fonts, or network access.

The white canvas groups offline preparation, coordinator-owned execution, and agent reasoning within a node. Light blue identifies graph topology and execution controls, pale green identifies node policies and result contracts, lavender identifies shared memory, and sand identifies capabilities and document access. The example workflow is illustrative, not a benchmark graph.

The canvas is 3080 by 1400 units, approximately 2.2:1. The first three preparation blocks have equal heights. Their three connecting arrows have equal lengths of approximately 66.667 units, aligning the bottom of Reviewed artifacts with the online execution blocks without resizing any preparation block. Reviewed artifacts use a white container with centered labels and four highlighted rows. They load the coordinator and initialize shared memory through separate arrows; their row colors match the corresponding runtime components.

Case input and case outcome sit outside the coordinator as incoming and outgoing data. The input includes pay stub and user inquiry examples; the outcome shows approved or denied as examples. The coordinator encloses task selection, checks, and result validation. Straight execution and return arrows connect it to the executable node. Validation either completes the case or selects the next task through a connector leaving its top edge. A separate output from validation records each step's results and evidence for audit and compliance review; it is an audit artifact, not an additional approval gate. Authority check connects bidirectionally to transaction review and document check in the illustrative workflow. Shared memory middleware, tool registry, and document middleware connect directly to the executable node. Arrow labels have no background masks. Inside the node, LLM task and typed result have borderless backgrounds.

The coordinator and executable node share the same left edge, 1080-unit width, and left-aligned heading inset. A 208-unit gap between shared memory and the node gives the bidirectional STATE connection room for its label. The node adds a subtitle explaining agent reasoning. Shared memory, the node, and the combined tool registry and document middleware stack share top and bottom edges, spanning 448 units. Validation uses a narrow, two-line title without a secondary description.

Typography uses shared SVG classes: component titles are 40 units, descriptions are 32 units, and connector labels and notes are 28 units. Phase and panel headings have separate roles. Change these classes rather than shrinking individual labels; shorten wording or adjust layout when a label no longer fits. Shared memory middleware uses a two-line heading, with extra spacing before its Variables, Facts + decisions, and Ontology context descriptions. The coordinator heading explicitly names STAGE.

Use Full size to inspect the diagram at its native width, or Fit width to return to the default view. Smaller screens scroll horizontally inside the figure. Grayscale changes the diagram and its SVG export.

Use Edit figure labels or click a diagram label to change wording. Save HTML preserves edits and the original labels for Reset labels. Download SVG exports the current diagram without the toolbar or editor. Keep replacement wording short; the diagram does not automatically resize its boxes.

The inline SVG is the single source of truth. Its coordinates define the layout; the script only edits text, switches view modes, and downloads the current document. Open the HTML directly to preview edits.

The approved figure is exported as `STAGE_Figure1_wide.svg` and a white-background `STAGE_Figure1_wide.png` at 6160 by 2800 pixels. The PNG is rendered from the diagram alone at twice its native resolution. The manuscript uses this PNG as a two-column figure at full text width in `../acl_latex.tex`, replacing the previous STAGE illustration. Re-export after changing the HTML to update the paper asset.
