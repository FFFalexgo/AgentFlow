import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent,
} from "react"
import {
  PlayIcon,
  PauseIcon,
  RotateCcwIcon,
  UploadIcon,
  CheckIcon,
  WorkflowIcon,
} from "lucide-react"
import { GraphCanvas, type DisplayGraph } from "@/components/graph-canvas"
import { PolicyPreview } from "@/components/policy-preview"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import type { ExecutionSnapshot, PolicyDocument } from "@/types"
import graphData from "../../../../graph/paystub_demo/package/graph.json"
import policyText from "../../../../graph/paystub_demo/package/policy.md?raw"
import preparationText from "../../../../graph/paystub_demo/package/preparation.md?raw"
import {
  DEMO_STAGES,
  STAGE_DURATION,
  UPLOAD_DURATION,
  demoNodeStatuses,
} from "./demo-script"

const graph: DisplayGraph = graphData
const NODE_IDS = Object.keys(graph.nodes)
const EMPTY_EXECUTION: ExecutionSnapshot = {
  execution_id: null,
  status: "idle",
  current_node_id: null,
  current_hook_id: null,
  history: [],
  hook_history: [],
  messages: [],
  usage: null,
  current_usage: null,
}
const DOCUMENTS: Record<string, PolicyDocument> = {
  policy: {
    package: "paystub_demo",
    source_id: "policy",
    title: "Paystub Demo",
    source: "policy.md",
    content: policyText,
  },
  demo_preparation: {
    package: "paystub_demo",
    source_id: "demo_preparation",
    title: "Document AI extraction",
    source: "preparation.md",
    content: preparationText,
  },
}

type Phase = "idle" | "uploading" | "ready" | "running" | "complete"

function PaystubThumbnail() {
  return (
    <svg
      className="demo-paystub-image"
      viewBox="0 0 120 156"
      role="img"
      aria-label="Illustrative masked paystub document"
    >
      <rect
        x="1"
        y="1"
        width="118"
        height="154"
        rx="5"
        fill="#f4f6f7"
        stroke="#b9c3c9"
      />
      <text x="12" y="21" fill="#1c3441" fontSize="10" fontWeight="700">
        PAYSTUB
      </text>
      <text x="12" y="33" fill="#526873" fontSize="6">
        SAMPLE · MASKED
      </text>
      <path
        d="M12 41H108 M12 76H108 M12 115H108 M12 139H108"
        stroke="#b7c6cd"
      />
      <text x="12" y="53" fill="#526873" fontSize="5">
        EMPLOYEE
      </text>
      <rect x="12" y="57" width="54" height="5" rx="1" fill="#334b57" />
      <text x="12" y="69" fill="#526873" fontSize="5">
        PAY PERIOD · XX / XX / XXXX
      </text>
      <text x="12" y="88" fill="#1c3441" fontSize="6">
        EARNINGS
      </text>
      <text x="106" y="88" fill="#1c3441" fontSize="6" textAnchor="end">
        AMOUNT
      </text>
      <path
        d="M12 95H62 M84 95H107 M12 103H58 M84 103H107"
        stroke="#a2b4bd"
        strokeWidth="3"
      />
      <text x="12" y="126" fill="#1c3441" fontSize="6" fontWeight="700">
        NET PAY
      </text>
      <rect x="79" y="120" width="28" height="7" rx="1" fill="#334b57" />
      <text x="12" y="149" fill="#526873" fontSize="5">
        FOR DEMONSTRATION ONLY
      </text>
    </svg>
  )
}

export function PaystubDemo() {
  const [phase, setPhase] = useState<Phase>("idle")
  const [stageIndex, setStageIndex] = useState(0)
  const [paused, setPaused] = useState(false)
  const [inspectedNode, setInspectedNode] = useState<string | null>(null)
  const [paneWidth, setPaneWidth] = useState(66.6667)
  const workspaceRef = useRef<HTMLElement>(null)
  const terminalRef = useRef<HTMLDivElement>(null)
  const resizeRef = useRef<{ x: number; width: number } | null>(null)
  const running = phase === "running"
  const complete = phase === "complete"
  const stage = DEMO_STAGES[stageIndex]
  const inspectedIds = useMemo(
    () =>
      inspectedNode
        ? [inspectedNode]
        : running || complete
          ? stage.nodes
          : DEMO_STAGES[0].nodes,
    [inspectedNode, running, complete, stage]
  )
  const highlights = useMemo(
    () =>
      inspectedIds
        .flatMap((id) => graph.nodes[id].policy_highlights ?? [])
        .filter(
          (span, index, spans) =>
            spans.findIndex(
              (other) =>
                other.source_id === span.source_id &&
                other.start_line === span.start_line &&
                other.end_line === span.end_line
            ) === index
        ),
    [inspectedIds]
  )
  const policy = DOCUMENTS[highlights[0]?.source_id ?? "policy"]
  const statuses = useMemo(
    () =>
      demoNodeStatuses(
        NODE_IDS,
        running || complete ? stageIndex : -1,
        complete
      ),
    [running, complete, stageIndex]
  )
  const focusNodeIds = complete ? NODE_IDS : running ? stage.nodes : undefined
  const selectNode = useCallback((id: string) => setInspectedNode(id), [])

  useEffect(() => {
    if (phase !== "uploading") return
    const timer = window.setTimeout(() => setPhase("ready"), UPLOAD_DURATION)
    return () => window.clearTimeout(timer)
  }, [phase])

  useEffect(() => {
    if (!running || paused) return
    const timer = window.setTimeout(() => {
      setInspectedNode(null)
      if (stageIndex + 1 === DEMO_STAGES.length) setPhase("complete")
      else setStageIndex((current) => current + 1)
    }, STAGE_DURATION)
    return () => window.clearTimeout(timer)
  }, [running, paused, stageIndex])

  useEffect(() => {
    const terminal = terminalRef.current
    terminal?.scrollTo({
      top: terminal.scrollHeight,
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
        ? "instant"
        : "smooth",
    })
  }, [phase, stageIndex])

  function reset() {
    setPhase("idle")
    setStageIndex(0)
    setPaused(false)
    setInspectedNode(null)
  }

  function startRun() {
    setStageIndex(0)
    setInspectedNode(null)
    setPaused(false)
    setPhase("running")
  }

  function resize(event: PointerEvent<HTMLDivElement>) {
    if (!resizeRef.current) return
    const width = workspaceRef.current?.clientWidth ?? window.innerWidth
    const minimum = Math.min(25, (280 / width) * 100)
    const next =
      resizeRef.current.width +
      ((resizeRef.current.x - event.clientX) / width) * 100
    setPaneWidth(Math.min(100 - minimum, Math.max(minimum, next)))
  }

  return (
    <main
      ref={workspaceRef}
      className={`graph-workspace standalone-demo${complete ? " demo-complete" : ""}`}
    >
      <div className="graph-stage">
        <GraphCanvas
          graph={graph}
          execution={EMPTY_EXECUTION}
          selectedNodeId={inspectedNode}
          onSelectNode={selectNode}
          nodeStatuses={statuses}
          focusNodeIds={focusNodeIds}
        />
        <header className="demo-graph-header">
          <WorkflowIcon aria-hidden="true" />
          <h1>Paystub Demo</h1>
          <p>
            {complete
              ? "Evaluation path complete"
              : running
                ? `Stage ${stageIndex + 1} of ${DEMO_STAGES.length}${paused ? " · Paused" : ""}`
                : "AgentFlow walkthrough"}
          </p>
        </header>
        <div className="demo-legend" aria-label="Graph status legend">
          <span>
            <i className="demo-dot-active" />
            Active
          </span>
          <span>
            <i className="demo-dot-done" />
            {complete ? "Evaluated" : "Visited"}
          </span>
          <span>
            <i className="demo-dot-skipped" />
            Not taken
          </span>
        </div>
      </div>
      <aside
        className="graph-inspector demo-inspector"
        style={{ "--graph-inspector-width": `${paneWidth}%` } as CSSProperties}
        aria-label="Paystub demo workspace"
      >
        <div
          className="graph-inspector-resize-handle"
          role="separator"
          aria-label="Resize details panel"
          aria-orientation="vertical"
          aria-valuenow={paneWidth}
          aria-valuemin={25}
          aria-valuemax={75}
          tabIndex={0}
          onPointerDown={(event) => {
            event.preventDefault()
            event.currentTarget.setPointerCapture(event.pointerId)
            resizeRef.current = { x: event.clientX, width: paneWidth }
          }}
          onPointerMove={resize}
          onPointerUp={(event) => {
            resizeRef.current = null
            event.currentTarget.releasePointerCapture(event.pointerId)
          }}
          onPointerCancel={() => {
            resizeRef.current = null
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
              event.preventDefault()
              setPaneWidth((width) =>
                Math.max(
                  25,
                  Math.min(75, width + (event.key === "ArrowLeft" ? 2 : -2))
                )
              )
            }
          }}
        />
        <div className="graph-node-inspector">
          <div className="demo-policy-split">
            <section className="graph-policy-pane" aria-label="Original policy">
              <PolicyPreview policy={policy} highlights={highlights} compact />
            </section>
            <section
              className="demo-paystub-details"
              aria-label="Paystub location and value"
            />
          </div>
          <section
            className="paystub-demo-panel demo-run-panel"
            aria-label="Paystub demo"
          >
            <header className="paystub-demo-heading">
              <h2>Paystub demo</h2>
              <Badge variant="outline">
                {complete
                  ? "Complete"
                  : running
                    ? paused
                      ? "Paused"
                      : "Running"
                    : phase === "uploading"
                      ? "Uploading…"
                      : phase === "ready"
                        ? "Ready"
                        : "Awaiting paystub"}
              </Badge>
            </header>
            <div className="demo-dialog-body">
              <figure className="demo-document-preview">
                <PaystubThumbnail />
                <figcaption>Demo paystub.pdf</figcaption>
              </figure>
              <div
                ref={terminalRef}
                className="demo-terminal"
                role="log"
                aria-live="polite"
                aria-label="Demo traversal log"
              >
                {phase === "idle" ? (
                  <p className="terminal-hint">
                    Upload the sample paystub to begin.
                  </p>
                ) : (
                  <>
                    <p>
                      <span className="terminal-prompt">$</span> upload Demo
                      paystub.pdf
                    </p>
                    <p>
                      {phase === "uploading"
                        ? "Uploading paystub…"
                        : "Paystub uploaded. Ready for AgentFlow."}
                    </p>
                    {(running || complete) && (
                      <>
                        <p>
                          <span className="terminal-prompt">$</span> run
                          Agentflow
                        </p>
                        {DEMO_STAGES.slice(0, stageIndex + 1).map(
                          (item, index) => (
                            <p
                              key={item.nodes[0]}
                              className={
                                index === stageIndex && running
                                  ? "terminal-current"
                                  : "terminal-history"
                              }
                            >
                              <span className="terminal-step">
                                [{String(index + 1).padStart(2, "0")}]
                              </span>{" "}
                              {item.message}
                            </p>
                          )
                        )}
                      </>
                    )}
                    {complete && (
                      <p className="terminal-current">
                        <CheckIcon aria-hidden="true" /> Evaluation path
                        complete. The 16 visited nodes are highlighted; unused
                        branches remain dimmed.
                      </p>
                    )}
                  </>
                )}
              </div>
            </div>
            <footer className="paystub-demo-actions">
              <div className="flex flex-wrap items-center gap-2">
                {phase === "idle" || phase === "uploading" ? (
                  <Button
                    size="sm"
                    disabled={phase === "uploading"}
                    onClick={() => setPhase("uploading")}
                  >
                    <UploadIcon data-icon="inline-start" />
                    {phase === "uploading" ? "Uploading…" : "Upload paystub"}
                  </Button>
                ) : running ? (
                  <Button
                    size="sm"
                    onClick={() => setPaused((value) => !value)}
                  >
                    {paused ? (
                      <PlayIcon data-icon="inline-start" />
                    ) : (
                      <PauseIcon data-icon="inline-start" />
                    )}
                    {paused ? "Resume" : "Pause"}
                  </Button>
                ) : (
                  <Button size="sm" onClick={startRun}>
                    <PlayIcon data-icon="inline-start" />
                    {complete ? "Run again" : "Run Agentflow"}
                  </Button>
                )}
                {phase !== "idle" && (
                  <Button size="sm" variant="ghost" onClick={reset}>
                    <RotateCcwIcon data-icon="inline-start" />
                    Reset
                  </Button>
                )}
                <span className="demo-simulation-note">
                  Simulated walkthrough
                </span>
              </div>
            </footer>
          </section>
        </div>
      </aside>
    </main>
  )
}
