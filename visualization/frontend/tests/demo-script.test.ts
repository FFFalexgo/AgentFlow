import { test } from "node:test"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import {
  DEMO_STAGES,
  STAGE_DURATION,
  UPLOAD_DURATION,
  VISITED_NODES,
  demoNodeStatuses,
} from "../src/demo/demo-script.ts"

const graph = JSON.parse(
  readFileSync(
    new URL("../../../graph/paystub_demo/package/graph.json", import.meta.url),
    "utf8"
  )
)
const ids = Object.keys(graph.nodes)

test("upload and stage timing match the demo brief", () => {
  assert.equal(UPLOAD_DURATION, 1000)
  assert.equal(STAGE_DURATION, 4000)
  assert.equal(DEMO_STAGES.length, 13)
})

test("every scripted transition follows an edge in the demo graph", () => {
  assert.equal(new Set(VISITED_NODES).size, 16)
  assert.equal(DEMO_STAGES[0].nodes[0], graph.entry_nodes[0])
  for (let i = 1; i < DEMO_STAGES.length; i++) {
    const previous = DEMO_STAGES[i - 1].nodes
    const targets = previous.flatMap(
      (id) =>
        graph.nodes[id].next ??
        Object.values(graph.nodes[id].branches).flatMap(
          (branch: any) => branch.next
        )
    )
    DEMO_STAGES[i].nodes.forEach((id) =>
      assert.ok(targets.includes(id), `${id} must follow the preceding stage`)
    )
  }
})

test("parallel checks run together while earlier nodes dim", () => {
  const firstParallel = demoNodeStatuses(ids, 1, false)
  assert.equal(firstParallel.document_ai_extraction, "visited")
  assert.deepEqual(
    ids.filter((id) => firstParallel[id] === "running"),
    DEMO_STAGES[1].nodes
  )
  const fields = demoNodeStatuses(ids, 8, false)
  assert.deepEqual(
    ids.filter((id) => fields[id] === "running"),
    DEMO_STAGES[8].nodes
  )
})

test("only selected branches run and bypassed branches dim at the branch", () => {
  for (const [index, stage] of DEMO_STAGES.entries()) {
    const states = demoNodeStatuses(ids, index, false)
    stage.skipped?.forEach((id) => assert.equal(states[id], "skipped"))
    stage.nodes.forEach((id) => assert.equal(states[id], "running"))
  }
  assert.deepEqual(DEMO_STAGES[10].nodes, ["ei_check_current_nonzero_b1"])
  assert.deepEqual(DEMO_STAGES[12].nodes, ["cpp_check_post_2024_combined_b4"])
})

test("completion lights the entire chosen path and dims all eight unused nodes", () => {
  const final = demoNodeStatuses(ids, 12, true)
  assert.equal(ids.filter((id) => final[id] === "completed").length, 16)
  assert.equal(ids.filter((id) => final[id] === "skipped").length, 8)
  assert.ok(VISITED_NODES.every((id) => final[id] === "completed"))
  assert.ok(
    Object.values(demoNodeStatuses(ids, -1, false)).every(
      (value) => value === "pending"
    )
  )
})
