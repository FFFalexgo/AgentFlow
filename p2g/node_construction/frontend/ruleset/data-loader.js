// Data access layer: turns a drag-and-drop or file-picker selection into the parsed dataset.
// Plain classic script (not a module) so the viewer also works when opened directly via file://.
(function () {
const REQUIRED_FILES = {
  "atomic-rules.json": "rules",
  "conditions.json": "conditions",
  "information.json": "information",
  "relations.json": "relations",
  "issues.json": "issues",
  "ontology.json": "ontology",
};

const OPTIONAL_FILES = {
  "run-manifest.json": "manifest",
  // Results of the node-construction steps; read by the construction stages, ignored by the ruleset graph.
  "unit_graph.json": "unitGraph",
  "node.json": "nodeJson",
  "params.json": "params",
};

class DatasetLoadError extends Error {
  constructor(message, missing = []) {
    super(message);
    this.name = "DatasetLoadError";
    this.missing = missing;
  }
}

function readFileEntry(entry) {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

function readDirectoryBatch(reader) {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

async function readAllDirectoryEntries(dirEntry) {
  const reader = dirEntry.createReader();
  const entries = [];
  // readEntries only returns a batch at a time and must be called until it is empty.
  for (;;) {
    const batch = await readDirectoryBatch(reader);
    if (batch.length === 0) break;
    entries.push(...batch);
  }
  return entries;
}

async function collectFilesFromEntry(entry, out) {
  if (entry.isFile) {
    const file = await readFileEntry(entry);
    file.depth = entry.fullPath.split("/").length;
    out.push(file);
    return;
  }
  if (entry.isDirectory) {
    const children = await readAllDirectoryEntries(entry);
    for (const child of children) {
      await collectFilesFromEntry(child, out);
    }
  }
}

/** Resolve a DataTransfer from a drop event into a flat list of File objects. */
async function filesFromDataTransfer(dataTransfer) {
  const items = Array.from(dataTransfer.items || []);
  const supportsEntries = items.length > 0 && typeof items[0].webkitGetAsEntry === "function";
  const files = [];
  if (supportsEntries) {
    const folders = [];
    for (const item of items) {
      const entry = item.webkitGetAsEntry && item.webkitGetAsEntry();
      if (entry) {
        if (entry.isDirectory) folders.push(entry.name);
        await collectFilesFromEntry(entry, files);
      } else if (item.getAsFile) {
        const file = item.getAsFile();
        if (file) files.push(file);
      }
    }
    // Only a single dropped folder identifies where the files came from.
    if (folders.length === 1 && items.length === 1) files.folderName = folders[0];
  } else {
    files.push(...Array.from(dataTransfer.files || []));
  }
  return files;
}

function readFileAsText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error(`Could not read ${file.name}`));
    reader.readAsText(file);
  });
}

function folderNameOf(files) {
  if (files.folderName) return files.folderName;
  const first = files.find((file) => file.webkitRelativePath);
  return first ? first.webkitRelativePath.split("/")[0] : null;
}

/** Parse a flat list of File objects into the dataset keyed by logical name. */
async function loadDataset(files) {
  const byName = new Map();
  const depthOf = (file) => file.depth ?? (file.webkitRelativePath ? file.webkitRelativePath.split("/").length : 0);
  for (const file of files) {
    // Match on the base filename; a same-named file in a sub-folder must not replace the one nearest the root.
    const known = byName.get(file.name);
    if (!known || depthOf(file) < depthOf(known)) byName.set(file.name, file);
  }

  const missing = Object.keys(REQUIRED_FILES).filter((name) => !byName.has(name));
  if (missing.length > 0) {
    throw new DatasetLoadError(`Missing required file(s): ${missing.join(", ")}`, missing);
  }

  const dataset = { folderName: folderNameOf(files) };
  for (const [fileName, key] of Object.entries({ ...REQUIRED_FILES, ...OPTIONAL_FILES })) {
    const file = byName.get(fileName);
    if (!file) continue;
    const text = await readFileAsText(file);
    try {
      dataset[key] = JSON.parse(text);
    } catch (error) {
      throw new DatasetLoadError(`Failed to parse ${fileName}: ${error.message}`);
    }
  }
  return dataset;
}

window.NCViewer = window.NCViewer || {};
window.NCViewer.dataLoader = { filesFromDataTransfer, loadDataset, DatasetLoadError };
})();
