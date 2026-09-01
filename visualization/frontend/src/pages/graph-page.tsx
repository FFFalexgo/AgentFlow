import {
  type ChangeEvent,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import {
  ChevronDownIcon,
  CloudIcon,
  EyeOffIcon,
  LoaderCircleIcon,
  MenuIcon,
  NetworkIcon,
  PaperclipIcon,
  PlayIcon,
  SendIcon,
  XIcon,
} from "lucide-react"
import { toast } from "sonner"

import { GraphCanvas } from "@/components/graph-canvas"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { ScrollArea } from "@/components/ui/scroll-area"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api } from "@/lib/api"
import { cn } from "@/lib/utils"
import type {
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  HookPhase,
  ProviderSettings,
  Usage,
} from "@/types"

const idleExecution: ExecutionSnapshot = {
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

const MAX_REQUEST_DOCUMENTS = 10
const MAX_REQUEST_DOCUMENT_BYTES = 12_000_000
const DEFAULT_INSPECTOR_WIDTH = 368
const MIN_INSPECTOR_WIDTH = 320
const MAX_INSPECTOR_WIDTH = 720
const hookPhases: HookPhase[] = ["pre_run", "post_run"]
type InspectorTab = "graph" | "overlay"
type ControlPanel = "graph" | "input" | "response"
type InspectorSelection =
  | { kind: "node"; id: string }
  | { kind: "terminal"; id: string }
  | { kind: "hook"; id: HookPhase }
  | null
function fileAsBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () =>
      reject(reader.error ?? new Error(`Could not read ${file.name}.`))
    reader.onload = () => {
      const result = String(reader.result ?? "")
      const separator = result.indexOf(",")
      resolve(separator >= 0 ? result.slice(separator + 1) : result)
    }
    reader.readAsDataURL(file)
  })
}

type GraphPageProps = {
  bootstrap: Bootstrap
  packagePath: string
  onPackageChange: (path: string) => void
  providerSettings: ProviderSettings
}

function statusVariant(status: string) {
  if (["failed", "blocked"].includes(status)) return "destructive" as const
  if (["ready", "completed", "running"].includes(status))
    return "default" as const
  return "outline" as const
}

function hookLabel(phase: HookPhase) {
  return phase === "pre_run" ? "Pre-run" : "Post-run"
}

function providerLabel(provider: ProviderSettings["provider"]) {
  return provider === "aws" ? "AWS Bedrock" : provider
}

function JsonValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return (
      <p className="text-xs text-muted-foreground">No response recorded.</p>
    )
  }
  return (
    <pre className="max-h-40 overflow-auto rounded-lg border bg-background/70 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap">
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  )
}

export function GraphPage({
  bootstrap,
  packagePath,
  onPackageChange,
  providerSettings,
}: GraphPageProps) {
  const [graph, setGraph] = useState<GraphDocument | null>(null)
  const [execution, setExecution] = useState<ExecutionSnapshot>(idleExecution)
  const [selection, setSelection] = useState<InspectorSelection>(null)
  const [request, setRequest] = useState("")
  const [requestFiles, setRequestFiles] = useState<File[]>([])
  const [recordModelCalls, setRecordModelCalls] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [visiblePanels, setVisiblePanels] = useState<
    Record<ControlPanel, boolean>
  >({ graph: true, input: true, response: true })
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("graph")
  const [inspectorWidth, setInspectorWidth] = useState(DEFAULT_INSPECTOR_WIDTH)
  const requestFileInputRef = useRef<HTMLInputElement>(null)
  const inspectorResizeRef = useRef<{
    pointerId: number
    startX: number
    startWidth: number
  } | null>(null)

  const loadGraph = useCallback(async () => {
    if (!packagePath) return
    setBusy("graph")
    try {
      setGraph(await api.graph(packagePath))
      setSelection(null)
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }, [packagePath])

  useEffect(() => {
    if (!packagePath) return
    let active = true
    api
      .graph(packagePath)
      .then((document) => {
        if (active) setGraph(document)
      })
      .catch((error: Error) => toast.error(error.message))
    return () => {
      active = false
    }
  }, [packagePath])

  useEffect(() => {
    if (
      !execution.execution_id ||
      !["starting", "running"].includes(execution.status)
    ) {
      return
    }
    const timer = window.setInterval(() => {
      api
        .execution()
        .then(setExecution)
        .catch(() => undefined)
    }, 600)
    return () => window.clearInterval(timer)
  }, [execution.execution_id, execution.status])

  const selectedNodeId = selection?.kind === "node" ? selection.id : null
  const selectedTerminalId =
    selection?.kind === "terminal" ? selection.id : null
  const selectedHookId = selection?.kind === "hook" ? selection.id : null
  const selectedNode =
    selectedNodeId && graph ? graph.nodes[selectedNodeId] : null
  const selectedHistory = useMemo(
    () =>
      execution.history
        .filter((entry) => entry.node_id === selectedNodeId)
        .at(-1) ?? null,
    [execution.history, selectedNodeId]
  )
  const selectedOverlay = graph?.overlay ?? null
  const selectedOverlayNode =
    selectedNodeId && selectedOverlay
      ? (selectedOverlay.nodes[selectedNodeId] ?? null)
      : null
  const selectedStatus =
    execution.current_node_id === selectedNodeId
      ? "running"
      : (selectedHistory?.status ?? "pending")
  const responseEntry = selectedHistory ?? execution.history.at(-1) ?? null
  const selectedNodeUsage =
    execution.current_node_id === selectedNodeId
      ? execution.current_usage
      : (selectedHistory?.usage ?? null)
  const selectedTerminal = (() => {
    if (!selectedTerminalId || !graph) return null
    const [, sourceId, ...outcomeParts] = selectedTerminalId.split(":")
    const outcome = outcomeParts.join(":")
    const sourceNode = graph.nodes[sourceId]
    const branch = sourceNode?.branches?.[outcome]
    if (!sourceNode || !branch || branch.next.length) return null
    const history =
      execution.history.filter((entry) => entry.node_id === sourceId).at(-1) ??
      null
    const status =
      history?.status === "completed"
        ? history.result?.outcome === outcome
          ? "completed"
          : "not taken"
        : "pending"
    return { sourceId, sourceNode, outcome, branch, history, status }
  })()
  const configuredHooks = graph?.overlay?.hooks ?? {}
  const visibleHookPhases = hookPhases.filter((phase) => configuredHooks[phase])
  const hookEntry = (phase: HookPhase) =>
    execution.hook_history.filter((entry) => entry.node_id === phase).at(-1) ??
    null
  const hookStatus = (phase: HookPhase) => {
    if (execution.current_hook_id === phase) return "running"
    if (execution.mode === "simulate" && execution.execution_id) {
      return "not_run"
    }
    return hookEntry(phase)?.status ?? "pending"
  }
  const selectedHookEntry = selectedHookId ? hookEntry(selectedHookId) : null
  const selectedHookStatus = selectedHookId
    ? hookStatus(selectedHookId)
    : "pending"
  const selectedHookUsage = selectedHookEntry?.usage ?? null
  const running = ["starting", "running"].includes(execution.status)
  const policyTitle = graph
    ? (Object.values(graph.policy_sources)[0]?.title ??
      graph.graph_metadata.policy_id)
    : ""
  const hasVisiblePanels = Object.values(visiblePanels).some(Boolean)
  const hasRequestPayload = Boolean(request.trim() || requestFiles.length)
  const activeProvider = providerSettings.provider
  const providerConnected =
    providerSettings.connections[activeProvider].status === "ready"
  const activeAgents = providerSettings.agents[activeProvider]
  const activeModels = Array.from(
    new Set(
      Object.values(activeAgents)
        .map((agent) => agent.model)
        .filter(Boolean)
    )
  )
  const providerStatusText = providerConnected
    ? `${providerLabel(activeProvider)} · Connected${activeModels.length ? ` · ${activeModels.join(" · ")}` : ""}`
    : "Disconnected"

  function selectRequestFiles(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const files = Array.from(input.files ?? [])
    input.value = ""
    if (files.length > MAX_REQUEST_DOCUMENTS) {
      toast.error(
        `Select at most ${MAX_REQUEST_DOCUMENTS} files for one request.`
      )
      return
    }
    if (
      files.reduce((total, file) => total + file.size, 0) >
      MAX_REQUEST_DOCUMENT_BYTES
    ) {
      toast.error("Request documents may total at most 12 MB.")
      return
    }
    const uniqueNames = new Set(files.map((file) => file.name.toLowerCase()))
    if (uniqueNames.size !== files.length) {
      toast.error("Request document filenames must be unique.")
      return
    }
    setRequestFiles(files)
  }

  async function requestDocuments() {
    return Promise.all(
      requestFiles.map(async (file) => ({
        name: file.name,
        media_type: file.type || "application/octet-stream",
        content_base64: await fileAsBase64(file),
      }))
    )
  }

  async function run(mode: "simulate" | "live") {
    setBusy(mode)
    try {
      const snapshot = await api.startExecution(
        packagePath,
        {
          text: request,
          retain_documents: false,
          documents: await requestDocuments(),
        },
        mode,
        providerSettings,
        recordModelCalls
      )
      setExecution(snapshot)
      toast.success(
        mode === "live" ? "Live execution started." : "Preview started."
      )
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  async function sendInput() {
    setBusy("message")
    try {
      setExecution(await api.sendMessage(request, await requestDocuments()))
      setRequest("")
      setRequestFiles([])
      toast.success("Operator input added to the execution.")
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  function clampInspectorWidth(width: number) {
    const viewportMaximum = Math.max(
      MIN_INSPECTOR_WIDTH,
      Math.min(MAX_INSPECTOR_WIDTH, window.innerWidth - 48)
    )
    return Math.min(viewportMaximum, Math.max(MIN_INSPECTOR_WIDTH, width))
  }

  function startInspectorResize(event: ReactPointerEvent<HTMLDivElement>) {
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    inspectorResizeRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startWidth: inspectorWidth,
    }
  }

  function resizeInspector(event: ReactPointerEvent<HTMLDivElement>) {
    const resize = inspectorResizeRef.current
    if (!resize || resize.pointerId !== event.pointerId) return
    event.preventDefault()
    setInspectorWidth(
      clampInspectorWidth(resize.startWidth + resize.startX - event.clientX)
    )
  }

  function finishInspectorResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (inspectorResizeRef.current?.pointerId !== event.pointerId) return
    inspectorResizeRef.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
  }

  function resizeInspectorWithKeyboard(
    event: ReactKeyboardEvent<HTMLDivElement>
  ) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return
    event.preventDefault()
    const change = event.key === "ArrowLeft" ? 24 : -24
    setInspectorWidth((width) => clampInspectorWidth(width + change))
  }

  const inspectorStyle = {
    "--graph-inspector-width": `${inspectorWidth}px`,
  } as CSSProperties
  const inspectorResizeHandle = (
    <div
      className="graph-inspector-resize-handle"
      role="separator"
      aria-label="Resize details panel"
      aria-orientation="vertical"
      aria-valuemin={MIN_INSPECTOR_WIDTH}
      aria-valuemax={MAX_INSPECTOR_WIDTH}
      aria-valuenow={inspectorWidth}
      tabIndex={0}
      onPointerDown={startInspectorResize}
      onPointerMove={resizeInspector}
      onPointerUp={finishInspectorResize}
      onPointerCancel={finishInspectorResize}
      onKeyDown={resizeInspectorWithKeyboard}
    />
  )

  return (
    <main className="graph-workspace">
      {graph ? (
        <GraphCanvas
          graph={graph}
          execution={execution}
          selectedNodeId={selectedNodeId ?? selectedTerminalId}
          onSelectNode={(id) =>
            setSelection({
              kind: id.startsWith("terminal:") ? "terminal" : "node",
              id,
            })
          }
        />
      ) : (
        <div className="flex h-full items-center justify-center text-muted-foreground">
          <NetworkIcon />
          <span className="ml-2 text-sm">Select a graph package</span>
        </div>
      )}

      <DropdownMenu>
        <DropdownMenuTrigger
          render={
            <Button
              variant="outline"
              size="icon-sm"
              className="absolute top-4 left-4 z-20 bg-background/90 shadow-sm"
              aria-label="Panel menu"
              title="Panel menu"
            />
          }
        >
          <MenuIcon />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-44">
          <DropdownMenuGroup>
            <DropdownMenuLabel>Panels</DropdownMenuLabel>
            {(
              [
                ["graph", "Graph"],
                ["input", "Input"],
                ["response", "Live response"],
              ] as const
            ).map(([panel, label]) => (
              <DropdownMenuCheckboxItem
                key={panel}
                checked={visiblePanels[panel]}
                onCheckedChange={(checked) =>
                  setVisiblePanels((current) => ({
                    ...current,
                    [panel]: checked,
                  }))
                }
              >
                {label}
              </DropdownMenuCheckboxItem>
            ))}
          </DropdownMenuGroup>
          <DropdownMenuSeparator />
          <DropdownMenuGroup>
            <DropdownMenuItem
              disabled={!hasVisiblePanels}
              onClick={() =>
                setVisiblePanels({
                  graph: false,
                  input: false,
                  response: false,
                })
              }
            >
              <EyeOffIcon />
              Hide all
            </DropdownMenuItem>
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>

      {hasVisiblePanels && (
        <div id="graph-controls" className="graph-controls">
          {visiblePanels.graph && (
            <Card size="sm" className="glass-card">
              <CardHeader>
                <CardTitle>Graph</CardTitle>
                <CardAction>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() =>
                      setVisiblePanels((current) => ({
                        ...current,
                        graph: false,
                      }))
                    }
                    aria-label="Dismiss Graph panel"
                  >
                    <XIcon data-icon="inline-start" />
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent>
                <FieldGroup className="gap-3">
                  <Field>
                    <FieldLabel htmlFor="graph-package" className="sr-only">
                      Graph package
                    </FieldLabel>
                    <div className="flex items-center gap-2">
                      <Select
                        value={packagePath}
                        onValueChange={(value) => {
                          if (!value) return
                          onPackageChange(value)
                        }}
                      >
                        <SelectTrigger
                          id="graph-package"
                          className="min-w-0 flex-1"
                        >
                          <SelectValue placeholder="Select a package" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            <SelectLabel>Available packages</SelectLabel>
                            {bootstrap.packages.map((item) => (
                              <SelectItem key={item.path} value={item.path}>
                                {item.graph_id} · {item.version}
                              </SelectItem>
                            ))}
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                      <Button
                        size="sm"
                        className="w-20"
                        onClick={loadGraph}
                        disabled={!packagePath || busy === "graph"}
                        aria-label="Load graph"
                      >
                        {busy === "graph" ? (
                          <LoaderCircleIcon
                            data-icon="inline-start"
                            className="animate-spin"
                          />
                        ) : (
                          <NetworkIcon data-icon="inline-start" />
                        )}
                        Load
                      </Button>
                    </div>
                  </Field>
                </FieldGroup>
              </CardContent>
            </Card>
          )}

          {visiblePanels.input && (
            <Card size="sm" className="glass-card run-request-card">
              <CardHeader>
                <CardTitle>Input</CardTitle>
                <CardAction>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() =>
                      setVisiblePanels((current) => ({
                        ...current,
                        input: false,
                      }))
                    }
                    aria-label="Dismiss Input panel"
                  >
                    <XIcon data-icon="inline-start" />
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <Field>
                  <FieldLabel htmlFor="user-request" className="sr-only">
                    {execution.execution_id &&
                    ["needs_review", "blocked"].includes(execution.status)
                      ? "Human response"
                      : "Request text"}
                  </FieldLabel>
                  <Textarea
                    id="user-request"
                    rows={3}
                    value={request}
                    onChange={(event) => setRequest(event.target.value)}
                    placeholder="Describe what this execution should evaluate."
                  />
                </Field>
                <Field>
                  <FieldLabel htmlFor="request-files" className="sr-only">
                    Request documents
                  </FieldLabel>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => requestFileInputRef.current?.click()}
                    >
                      <PaperclipIcon data-icon="inline-start" />
                      Add documents
                    </Button>
                    <Input
                      ref={requestFileInputRef}
                      id="request-files"
                      type="file"
                      multiple
                      className="sr-only"
                      onChange={selectRequestFiles}
                    />
                    <span className="text-xs text-muted-foreground">
                      Up to 10 files / 12 MB · not retained after the session
                    </span>
                  </div>
                  {requestFiles.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {requestFiles.map((file) => (
                        <Badge
                          key={`${file.name}-${file.size}-${file.lastModified}`}
                          variant="secondary"
                        >
                          <span className="max-w-44 truncate">{file.name}</span>
                        </Badge>
                      ))}
                      <Button
                        variant="ghost"
                        size="xs"
                        onClick={() => setRequestFiles([])}
                      >
                        Clear
                      </Button>
                    </div>
                  )}
                </Field>
                <Field orientation="horizontal">
                  <input
                    id="record-model-calls"
                    type="checkbox"
                    checked={recordModelCalls}
                    onChange={(event) =>
                      setRecordModelCalls(event.currentTarget.checked)
                    }
                    className="size-4 accent-primary"
                  />
                  <FieldLabel htmlFor="record-model-calls">
                    Record detailed model calls
                  </FieldLabel>
                </Field>
                <div className="flex flex-wrap gap-2">
                  {execution.execution_id &&
                    ["needs_review", "blocked"].includes(execution.status) && (
                      <Button
                        size="sm"
                        onClick={sendInput}
                        disabled={!hasRequestPayload || busy === "message"}
                      >
                        <SendIcon data-icon="inline-start" />
                        Send response
                      </Button>
                    )}
                  <Button
                    size="sm"
                    onClick={() => run("simulate")}
                    disabled={!hasRequestPayload || running}
                  >
                    <PlayIcon data-icon="inline-start" />
                    Preview
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => run("live")}
                    disabled={!hasRequestPayload || running}
                  >
                    <CloudIcon data-icon="inline-start" />
                    Run live
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {visiblePanels.response && (
            <Card size="sm" className="graph-response glass-card">
              <CardHeader className="pr-4 has-data-[slot=card-action]:grid-cols-[minmax(0,1fr)_auto]">
                <CardTitle className="min-w-0">Live response</CardTitle>
                {responseEntry && (
                  <CardDescription className="min-w-0 break-all">
                    {responseEntry.node_id} · attempt {responseEntry.attempt}
                  </CardDescription>
                )}
                <CardAction className="flex items-center gap-1">
                  {execution.status !== "idle" && (
                    <Badge variant={statusVariant(execution.status)}>
                      {execution.status}
                    </Badge>
                  )}
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() =>
                      setVisiblePanels((current) => ({
                        ...current,
                        response: false,
                      }))
                    }
                    aria-label="Dismiss Live response panel"
                  >
                    <XIcon data-icon="inline-start" />
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent>
                {visibleHookPhases.length > 0 && (
                  <div
                    className="mb-3 flex flex-col items-start gap-2 border-b pb-3"
                    aria-label="Lifecycle hooks"
                  >
                    <span className="text-[9px] font-semibold tracking-[0.12em] text-muted-foreground uppercase">
                      Hooks
                    </span>
                    <div className="flex w-full flex-wrap gap-1.5">
                      {visibleHookPhases.map((phase) => {
                        const status = hookStatus(phase)
                        const entry = hookEntry(phase)
                        const description =
                          entry?.result?.summary ??
                          entry?.errors?.[0]?.message ??
                          status.replaceAll("_", " ")
                        return (
                          <button
                            key={phase}
                            type="button"
                            className={cn(
                              "grid min-w-28 cursor-pointer grid-cols-[auto_1fr] items-center gap-x-2 rounded-md border bg-background/60 px-2.5 py-2 text-left transition-colors hover:bg-accent/60 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                              selectedHookId === phase &&
                                "border-foreground/60 bg-accent/60"
                            )}
                            onClick={() =>
                              setSelection({ kind: "hook", id: phase })
                            }
                            aria-pressed={selectedHookId === phase}
                            aria-label={`${hookLabel(phase)} hook, ${description}`}
                            title={description}
                          >
                            <i
                              className={cn(
                                "row-span-2 size-1.5 rounded-full bg-muted-foreground",
                                status === "running" &&
                                  "bg-primary motion-safe:animate-pulse",
                                status === "completed" && "bg-chart-2",
                                status === "failed" && "bg-destructive"
                              )}
                              aria-hidden="true"
                            />
                            <span className="text-[11px] leading-none font-semibold">
                              {hookLabel(phase)}
                            </span>
                            <small className="mt-0.5 text-[9px] leading-none text-muted-foreground capitalize">
                              {status.replaceAll("_", " ")}
                            </small>
                          </button>
                        )
                      })}
                    </div>
                  </div>
                )}
                {responseEntry || execution.error ? (
                  <JsonValue
                    value={
                      responseEntry?.result ??
                      responseEntry?.errors?.[0]?.message ??
                      execution.error
                    }
                  />
                ) : (
                  <p className="text-xs text-muted-foreground">
                    Node responses will appear here during execution.
                  </p>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {(selectedTerminal || selectedNode || selectedHookId) && (
        <div className="graph-inspector" style={inspectorStyle}>
          {inspectorResizeHandle}
          {selectedTerminal && selectedTerminalId && (
            <Card size="sm" className="graph-inspector-card glass-card">
              <CardHeader className="border-b">
                <CardTitle>Terminal outcome</CardTitle>
                <CardDescription className="font-mono text-[11px]">
                  {selectedTerminal.outcome}
                </CardDescription>
                <CardAction className="flex items-center gap-2">
                  <Badge variant={statusVariant(selectedTerminal.status)}>
                    {selectedTerminal.status}
                  </Badge>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => setSelection(null)}
                    aria-label="Close terminal details"
                  >
                    <XIcon data-icon="inline-start" />
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent className="min-h-0 flex-1 p-0">
                <ScrollArea className="h-full">
                  <div className="flex flex-col gap-5 p-4">
                    <Detail
                      title="Decision node"
                      value={`${selectedTerminal.sourceNode.title} (${selectedTerminal.sourceId})`}
                    />
                    <section>
                      <p className="mb-1.5 text-xs font-medium tracking-wider text-muted-foreground uppercase">
                        Outcome code
                      </p>
                      <code className="rounded-md border bg-background/70 px-2 py-1 font-mono text-xs">
                        {selectedTerminal.outcome}
                      </code>
                    </section>
                    <Detail
                      title="Terminal condition"
                      value={selectedTerminal.branch.description}
                    />
                    <Detail
                      title="Decision requirement"
                      value={selectedTerminal.sourceNode.result_requirement}
                    />
                    <Disclosure
                      title="References"
                      value={{
                        policy: selectedTerminal.sourceNode.policy_refs,
                        knowledge: selectedTerminal.sourceNode.knowledge_refs,
                      }}
                    />
                    <section>
                      <p className="mb-2 text-xs font-medium tracking-wider text-muted-foreground uppercase">
                        Decision result
                      </p>
                      <JsonValue
                        value={
                          selectedTerminal.history?.result ??
                          (selectedTerminal.history?.errors.length
                            ? selectedTerminal.history.errors
                            : null)
                        }
                      />
                    </section>
                  </div>
                </ScrollArea>
              </CardContent>
            </Card>
          )}

          {selectedNode && selectedNodeId && (
            <Card size="sm" className="graph-inspector-card glass-card">
              <CardHeader className="border-b">
                <CardTitle>{selectedNode.title}</CardTitle>
                <CardDescription className="font-mono text-[11px]">
                  {selectedNodeId}
                </CardDescription>
                <CardAction className="flex items-center gap-2">
                  <Badge variant={statusVariant(selectedStatus)}>
                    {selectedStatus}
                  </Badge>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => setSelection(null)}
                    aria-label="Close node details"
                  >
                    <XIcon data-icon="inline-start" />
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent className="min-h-0 flex-1 p-0">
                <Tabs
                  value={inspectorTab}
                  onValueChange={(value) =>
                    setInspectorTab(value as InspectorTab)
                  }
                  className="h-full min-h-0 gap-0"
                >
                  <TabsList
                    variant="line"
                    className="h-10 w-full shrink-0 rounded-none border-b px-4"
                  >
                    <TabsTrigger value="graph">Graph</TabsTrigger>
                    <TabsTrigger value="overlay">Overlay</TabsTrigger>
                  </TabsList>
                  <TabsContent value="graph" className="min-h-0">
                    <ScrollArea className="h-full">
                      <div className="flex flex-col gap-5 p-4">
                        {selectedHistory?.agent_record?.model && (
                          <Badge className="self-start" variant="outline">
                            {selectedHistory.agent_record.model}
                          </Badge>
                        )}
                        <Detail title="Prompt" value={selectedNode.prompt} />
                        <Detail
                          title="Required output"
                          value={selectedNode.result_requirement}
                        />
                        <ToolTags
                          toolCallCounts={
                            selectedNodeUsage?.tool_call_counts ?? {}
                          }
                        />
                        <SkillTags skills={selectedNode.skills} />
                        {selectedNodeUsage && (
                          <UsageMetrics
                            title={
                              execution.current_node_id === selectedNodeId
                                ? "Current node usage"
                                : "Node usage"
                            }
                            usage={selectedNodeUsage}
                            wallLatencyMs={
                              execution.current_node_id === selectedNodeId
                                ? null
                                : elapsedMs(
                                    selectedHistory?.started_at,
                                    selectedHistory?.completed_at
                                  )
                            }
                          />
                        )}
                        <Disclosure
                          title="Control"
                          value={selectedNode.control}
                        />
                        <Disclosure
                          title="References"
                          value={{
                            policy: selectedNode.policy_refs,
                            knowledge: selectedNode.knowledge_refs,
                          }}
                        />
                        <LatestResponse
                          value={
                            selectedHistory?.result ?? selectedHistory?.errors
                          }
                        />
                      </div>
                    </ScrollArea>
                  </TabsContent>
                  <TabsContent value="overlay" className="min-h-0">
                    <ScrollArea className="h-full">
                      <div className="flex flex-col gap-5 p-4">
                        {selectedOverlayNode?.guidance ? (
                          <Detail
                            title="Guidance"
                            value={selectedOverlayNode.guidance}
                          />
                        ) : (
                          <p className="text-sm text-muted-foreground">
                            No node-specific overlay guidance.
                          </p>
                        )}
                        <SkillTags skills={selectedOverlayNode?.skills ?? []} />
                        <Disclosure
                          title="References"
                          value={{
                            knowledge:
                              selectedOverlayNode?.knowledge_refs ?? [],
                          }}
                        />
                      </div>
                    </ScrollArea>
                  </TabsContent>
                </Tabs>
              </CardContent>
            </Card>
          )}

          {selectedHookId && (
            <Card size="sm" className="graph-inspector-card glass-card">
              <CardHeader className="border-b">
                <CardTitle>{hookLabel(selectedHookId)} hook</CardTitle>
                <CardDescription className="font-mono text-[11px]">
                  {selectedHookId}
                </CardDescription>
                <CardAction className="flex items-center gap-2">
                  <Badge variant={statusVariant(selectedHookStatus)}>
                    {selectedHookStatus.replaceAll("_", " ")}
                  </Badge>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => setSelection(null)}
                    aria-label="Close hook details"
                  >
                    <XIcon data-icon="inline-start" />
                  </Button>
                </CardAction>
              </CardHeader>
              <CardContent className="min-h-0 flex-1 p-0">
                <ScrollArea className="h-full">
                  <div className="flex flex-col gap-5 p-4">
                    {selectedHookEntry?.agent_record?.model && (
                      <Badge className="self-start" variant="outline">
                        {selectedHookEntry.agent_record.model}
                      </Badge>
                    )}
                    <Detail
                      title="Configured class"
                      value={
                        configuredHooks[selectedHookId] ?? "Not configured"
                      }
                    />
                    {selectedHookEntry && (
                      <Detail
                        title="Attempt"
                        value={String(selectedHookEntry.attempt)}
                      />
                    )}
                    {selectedHookUsage && (
                      <UsageMetrics
                        title="Hook usage"
                        usage={selectedHookUsage}
                        wallLatencyMs={
                          execution.current_hook_id === selectedHookId
                            ? null
                            : elapsedMs(
                                selectedHookEntry?.started_at,
                                selectedHookEntry?.completed_at
                              )
                        }
                      />
                    )}
                    <LatestResponse
                      value={
                        selectedHookEntry?.result ??
                        selectedHookEntry?.errors ??
                        (execution.current_hook_id === selectedHookId
                          ? "Hook is running."
                          : null)
                      }
                    />
                  </div>
                </ScrollArea>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      <div className="graph-status-panel">
        <p className="graph-package-name">{policyTitle}</p>
        <div className="graph-legend" aria-hidden="true">
          {["pending", "running", "completed", "needs review"].map((status) => (
            <span key={status}>
              <i className={`legend-dot is-${status.replace(" ", "_")}`} />
              {status}
            </span>
          ))}
        </div>
      </div>

      <div
        className={cn(
          "provider-run-status",
          providerConnected ? "is-connected" : "is-disconnected",
          execution.usage && "has-session-usage"
        )}
        role="status"
        aria-live="polite"
        title={providerStatusText}
      >
        <i aria-hidden="true" />
        <span>{providerStatusText}</span>
      </div>

      {execution.usage && (
        <section className="graph-session-usage" aria-label="Session usage">
          <p>Session usage</p>
          <dl>
            {usageMetrics(
              execution.usage,
              elapsedMs(execution.started_at, execution.completed_at)
            ).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
    </main>
  )
}

function Detail({ title, value }: { title: string; value: string }) {
  return (
    <section>
      <p className="mb-1.5 text-xs font-medium tracking-wider text-muted-foreground uppercase">
        {title}
      </p>
      <p className="text-[13px] leading-relaxed">{value}</p>
    </section>
  )
}

function SkillTags({
  skills,
}: {
  skills: Array<Record<string, unknown> | string>
}) {
  return (
    <section>
      <p className="mb-2 text-xs font-medium tracking-wider text-muted-foreground uppercase">
        Skills
      </p>
      {skills.length ? (
        <div className="flex flex-wrap gap-2">
          {skills.map((skill, index) => {
            const label =
              typeof skill === "string"
                ? skill
                : typeof skill.ref === "string"
                  ? skill.ref
                  : JSON.stringify(skill)
            return (
              <Badge
                key={`${label}-${index}`}
                variant="secondary"
                title={label}
              >
                {label}
              </Badge>
            )
          })}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          No skills bound in this layer.
        </p>
      )}
    </section>
  )
}

function ToolTags({
  toolCallCounts,
}: {
  toolCallCounts: Record<string, number>
}) {
  const tools = Object.entries(toolCallCounts).sort(([left], [right]) =>
    left.localeCompare(right)
  )
  return (
    <section>
      <p className="mb-2 text-xs font-medium tracking-wider text-muted-foreground uppercase">
        Tools
      </p>
      {tools.length ? (
        <div className="flex flex-wrap gap-2">
          {tools.map(([name, count]) => (
            <Badge key={name} variant="secondary" title={name}>
              {name}
              {count > 1 && (
                <span className="text-muted-foreground">×{count}</span>
              )}
            </Badge>
          ))}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          No tool calls recorded for this node.
        </p>
      )}
    </section>
  )
}

function Disclosure({ title, value }: { title: string; value: unknown }) {
  const [open, setOpen] = useState(false)

  return (
    <Collapsible open={open} onOpenChange={(nextOpen) => setOpen(nextOpen)}>
      <CollapsibleTrigger
        render={
          <Button
            variant="ghost"
            size="sm"
            className="w-full justify-between px-0"
          />
        }
      >
        <span className="text-xs font-medium tracking-wider text-muted-foreground uppercase">
          {title}
        </span>
        <ChevronDownIcon
          data-icon="inline-end"
          className={cn(
            "text-muted-foreground transition-transform",
            open && "rotate-180"
          )}
        />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <pre className="mt-2 overflow-auto rounded-lg border bg-background/70 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap">
          {JSON.stringify(value, null, 2)}
        </pre>
      </CollapsibleContent>
    </Collapsible>
  )
}

function LatestResponse({ value }: { value: unknown }) {
  return (
    <section>
      <p className="mb-2 text-xs font-medium tracking-wider text-muted-foreground uppercase">
        Latest response
      </p>
      <JsonValue value={value} />
    </section>
  )
}

function UsageMetrics({
  title,
  usage,
  wallLatencyMs,
}: {
  title: string
  usage: Usage
  wallLatencyMs: number | null
}) {
  const metrics = usageMetrics(usage, wallLatencyMs)

  return (
    <section>
      <p className="mb-2 text-xs font-medium tracking-wider text-muted-foreground uppercase">
        {title}
      </p>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-3">
        {metrics.map(([label, value]) => (
          <div key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="mt-0.5 font-mono">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function usageMetrics(
  usage: Usage,
  wallLatencyMs: number | null
): Array<[string, string]> {
  const metrics: Array<[string, string]> = [
    ...(usage.model_call_count === undefined
      ? []
      : [["Model calls", String(usage.model_call_count)] as [string, string]]),
    ...(usage.tool_call_counts === undefined
      ? []
      : [
          [
            "Tool calls",
            Object.entries(usage.tool_call_counts)
              .sort(([left], [right]) => left.localeCompare(right))
              .map(([name, count]) => `${name}: ${count}`)
              .join(", ") || "None",
          ] as [string, string],
        ]),
    ["Input", formatTokenCount(usage.input_tokens)],
    ["Output", formatTokenCount(usage.output_tokens)],
    ["Cache read", formatTokenCount(usage.cache_read_tokens)],
    ["Cache write", formatTokenCount(usage.cache_write_tokens)],
    ["Model latency", formatDuration(usage.model_latency_ms)],
  ]
  if (wallLatencyMs !== null) {
    metrics.push(["Wall latency", formatDuration(wallLatencyMs)])
  }
  return metrics
}

function formatTokenCount(tokens: number): string {
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(2)}M`
  if (tokens >= 1_000) return `${(tokens / 1_000).toFixed(2)}K`
  return tokens.toFixed(2)
}

function elapsedMs(
  startedAt: string | undefined,
  completedAt: string | null | undefined
): number | null {
  if (!startedAt) return null
  const started = Date.parse(startedAt)
  const completed = completedAt ? Date.parse(completedAt) : Date.now()
  return Number.isFinite(started) && Number.isFinite(completed)
    ? Math.max(0, completed - started)
    : null
}

function formatDuration(milliseconds: number): string {
  return milliseconds < 1000
    ? `${milliseconds.toFixed(2)} ms`
    : `${(milliseconds / 1000).toFixed(2)} s`
}
