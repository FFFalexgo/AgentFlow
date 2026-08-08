import {
  type ChangeEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import {
  ChevronDownIcon,
  CloudIcon,
  FolderUpIcon,
  LoaderCircleIcon,
  NetworkIcon,
  PaperclipIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PlayIcon,
  RadioIcon,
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
  BedrockCredentials,
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  HookPhase,
  ModelSummary,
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

const emptyCredentials: BedrockCredentials = {
  access_key_id: "",
  secret_access_key: "",
  session_token: "",
}

const RUNTIME_REQUEST_ONLY = "__runtime_request_only__"
const MAX_REQUEST_ATTACHMENTS = 10
const MAX_REQUEST_ATTACHMENT_BYTES = 12_000_000
const hookPhases: HookPhase[] = ["pre_run", "post_run"]
type InspectorSelection =
  { kind: "node"; id: string } | { kind: "hook"; id: HookPhase } | null
const credentialFieldByVariable: Record<string, keyof BedrockCredentials> = {
  AWS_ACCESS_KEY_ID: "access_key_id",
  AWS_SECRET_ACCESS_KEY: "secret_access_key",
  AWS_SESSION_TOKEN: "session_token",
}

function parseAwsCredentialBlock(block: string) {
  const credentials = { ...emptyCredentials }
  for (const sourceLine of block.split(/\r?\n/)) {
    const line = sourceLine.trim()
    if (!line) continue
    const match = line.match(
      /^(?:export\s+)?(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN)\s*=\s*(.*)$/
    )
    if (!match) {
      throw new Error('AWS credentials must use export AWS_NAME="value" lines.')
    }
    const field = credentialFieldByVariable[match[1]]
    let value = match[2].trim()
    const quote = value[0]
    if (quote === '"' || quote === "'") {
      if (!value.endsWith(quote)) {
        throw new Error(`AWS credential ${match[1]} has an unmatched quote.`)
      }
      value = value.slice(1, -1)
    }
    credentials[field] = value
  }
  return credentials
}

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
}

function statusVariant(status: string) {
  if (["failed", "blocked"].includes(status)) return "destructive" as const
  if (["ready", "completed", "running"].includes(status))
    return "default" as const
  return "outline" as const
}

function awsStatusLabel(status: string) {
  return (
    {
      not_tested: "disconnected",
      checking: "connecting",
      ready: "connected",
    }[status] ?? status.replaceAll("_", " ")
  )
}

function hookLabel(phase: HookPhase) {
  return phase === "pre_run" ? "Pre-run" : "Post-run"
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
}: GraphPageProps) {
  const [graph, setGraph] = useState<GraphDocument | null>(null)
  const [execution, setExecution] = useState<ExecutionSnapshot>(idleExecution)
  const [selection, setSelection] = useState<InspectorSelection>(null)
  const [inputPackagePath, setInputPackagePath] = useState("")
  const [inputPackages, setInputPackages] = useState(bootstrap.input_packages)
  const [request, setRequest] = useState("")
  const [requestFiles, setRequestFiles] = useState<File[]>([])
  const [credentialBlock, setCredentialBlock] = useState("")
  const [credentialsOpen, setCredentialsOpen] = useState(
    bootstrap.aws.status !== "ready"
  )
  const [agents, setAgents] = useState(bootstrap.agents)
  const [models, setModels] = useState<ModelSummary[]>([])
  const [awsStatus, setAwsStatus] = useState(bootstrap.aws.status)
  const [busy, setBusy] = useState<string | null>(null)
  const [controlsOpen, setControlsOpen] = useState(true)
  const folderInputRef = useRef<HTMLInputElement>(null)
  const requestFileInputRef = useRef<HTMLInputElement>(null)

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
  const selectedPackage = bootstrap.packages.find(
    (item) => item.path === packagePath
  )
  const availableInputPackages = inputPackages.filter(
    (item) => item.policy_id === selectedPackage?.policy_id
  )
  const selectedInputName = inputPackagePath
    ? (availableInputPackages.find((item) => item.path === inputPackagePath)
        ?.name ?? inputPackagePath)
    : "None"
  const graphName = packagePath.split("/").filter(Boolean).at(-1) ?? ""
  const hasRequestPayload = Boolean(
    request.trim() || requestFiles.length || inputPackagePath
  )

  async function checkAws() {
    setBusy("aws")
    setAwsStatus("checking")
    try {
      const credentials = parseAwsCredentialBlock(credentialBlock)
      const result = await api.checkAws(credentials)
      setModels(result.models)
      setAwsStatus(result.status)
      if (result.status === "ready") {
        setCredentialsOpen(false)
        toast.success(
          `Connected. ${result.models.length} Bedrock text models available.`
        )
      } else {
        setCredentialsOpen(true)
        toast.error(result.error || "Bedrock connection failed.")
      }
    } catch (error) {
      setAwsStatus("failed")
      setCredentialsOpen(true)
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  function selectRequestFiles(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const files = Array.from(input.files ?? [])
    input.value = ""
    if (files.length > MAX_REQUEST_ATTACHMENTS) {
      toast.error(
        `Select at most ${MAX_REQUEST_ATTACHMENTS} files for one request.`
      )
      return
    }
    if (
      files.reduce((total, file) => total + file.size, 0) >
      MAX_REQUEST_ATTACHMENT_BYTES
    ) {
      toast.error("Request attachments may total at most 12 MB.")
      return
    }
    const uniqueNames = new Set(files.map((file) => file.name.toLowerCase()))
    if (uniqueNames.size !== files.length) {
      toast.error("Attachment filenames must be unique.")
      return
    }
    setRequestFiles(files)
  }

  async function requestAttachments() {
    return Promise.all(
      requestFiles.map(async (file) => ({
        name: file.name,
        media_type: file.type || "application/octet-stream",
        content_base64: await fileAsBase64(file),
      }))
    )
  }

  async function importInputFolder(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const selectedFiles = Array.from(input.files ?? [])
    if (!selectedPackage || !selectedFiles.length) {
      input.value = ""
      return
    }
    const fileEntries = selectedFiles.map((file) => {
      const parts = (file.webkitRelativePath || file.name)
        .split("/")
        .filter(Boolean)
      const [folderName, ...relativeParts] = parts
      return {
        file,
        folderName,
        path: (relativeParts.length ? relativeParts : [folderName]).join("/"),
      }
    })
    const folderNames = new Set(fileEntries.map((entry) => entry.folderName))
    if (folderNames.size !== 1) {
      toast.error("Select one input folder at a time.")
      input.value = ""
      return
    }

    setBusy("input")
    try {
      const imported = await api.importInputPackage(
        packagePath,
        fileEntries[0].folderName,
        await Promise.all(
          fileEntries.map(async ({ file, path }) => ({
            path,
            content_base64: await fileAsBase64(file),
          }))
        )
      )
      setInputPackages((current) =>
        [
          ...current.filter((item) => item.path !== imported.path),
          imported,
        ].sort((left, right) => left.name.localeCompare(right.name))
      )
      setInputPackagePath(imported.path)
      toast.success(
        `${imported.name} imported with ${selectedFiles.length} files.`
      )
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      input.value = ""
      setBusy(null)
    }
  }

  async function run(mode: "simulate" | "live") {
    setBusy(mode)
    try {
      const credentials =
        mode === "live"
          ? parseAwsCredentialBlock(credentialBlock)
          : emptyCredentials
      const snapshot = await api.startExecution(
        packagePath,
        inputPackagePath,
        request,
        mode,
        credentials,
        agents,
        await requestAttachments()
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
      setExecution(await api.sendMessage(request, await requestAttachments()))
      setRequest("")
      setRequestFiles([])
      toast.success("Operator input added to the execution.")
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  const modelOptions = [...models]
  Object.values(agents).forEach((modelId) => {
    if (modelId && !modelOptions.some((model) => model.id === modelId)) {
      modelOptions.unshift({
        id: modelId,
        name: modelId,
        provider: "Configured",
        streaming: false,
      })
    }
  })

  return (
    <main className="graph-workspace">
      {graph ? (
        <GraphCanvas
          graph={graph}
          execution={execution}
          selectedNodeId={selectedNodeId}
          onSelectNode={(id) => setSelection({ kind: "node", id })}
        />
      ) : (
        <div className="flex h-full items-center justify-center text-muted-foreground">
          <NetworkIcon />
          <span className="ml-2 text-sm">Select a graph package</span>
        </div>
      )}

      <Button
        variant="outline"
        size="icon-sm"
        className="absolute top-4 left-4 z-20 bg-background/90 shadow-sm"
        onClick={() => setControlsOpen((open) => !open)}
        aria-controls="graph-controls"
        aria-expanded={controlsOpen}
        aria-label={controlsOpen ? "Hide controls" : "Show controls"}
        title={controlsOpen ? "Hide controls" : "Show controls"}
      >
        {controlsOpen ? <PanelLeftCloseIcon /> : <PanelLeftOpenIcon />}
      </Button>

      <div
        id="graph-controls"
        className="graph-controls"
        hidden={!controlsOpen}
      >
        <Card size="sm" className="glass-card">
          <CardHeader>
            <CardTitle>Graph package</CardTitle>
            <CardDescription>
              Load a validated DAG and optional reusable inputs.
            </CardDescription>
            {graph && (
              <CardAction>
                <Badge variant="outline">
                  {Object.keys(graph.nodes).length} nodes
                </Badge>
              </CardAction>
            )}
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
                      setInputPackagePath("")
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
              <Field>
                <FieldLabel htmlFor="input-source">Input source</FieldLabel>
                <div className="flex items-center gap-2">
                  <Select
                    value={inputPackagePath || RUNTIME_REQUEST_ONLY}
                    onValueChange={(value) => {
                      if (!value) return
                      setInputPackagePath(
                        value === RUNTIME_REQUEST_ONLY ? "" : value
                      )
                    }}
                    disabled={!selectedPackage}
                  >
                    <SelectTrigger id="input-source" className="min-w-0 flex-1">
                      <SelectValue>{selectedInputName}</SelectValue>
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        <SelectLabel>
                          {selectedPackage?.policy_id ?? "Policy inputs"}
                        </SelectLabel>
                        <SelectItem value={RUNTIME_REQUEST_ONLY}>
                          None
                        </SelectItem>
                        {availableInputPackages.map((item) => (
                          <SelectItem key={item.path} value={item.path}>
                            {item.name}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                  <Button
                    size="sm"
                    className="w-20"
                    onClick={() => folderInputRef.current?.click()}
                    disabled={!selectedPackage || busy === "input"}
                  >
                    {busy === "input" ? (
                      <LoaderCircleIcon
                        data-icon="inline-start"
                        className="animate-spin"
                      />
                    ) : (
                      <FolderUpIcon data-icon="inline-start" />
                    )}
                    Import
                  </Button>
                  <input
                    ref={folderInputRef}
                    type="file"
                    className="sr-only"
                    multiple
                    onChange={importInputFolder}
                    aria-label="Import input folder"
                    {...{ webkitdirectory: "" }}
                  />
                </div>
              </Field>
            </FieldGroup>
          </CardContent>
        </Card>

        <Card size="sm" className="glass-card">
          <CardHeader>
            <CardTitle>AWS control</CardTitle>
            <CardDescription>
              {bootstrap.aws.region ?? "No region"}
            </CardDescription>
            <CardAction>
              <Badge variant={statusVariant(awsStatus)}>
                {awsStatusLabel(awsStatus)}
              </Badge>
            </CardAction>
          </CardHeader>
          <CardContent>
            <FieldGroup className="gap-3">
              {Object.keys(agents).map((role) => (
                <Field key={role}>
                  <FieldLabel htmlFor={`agent-${role}`}>
                    {role} model
                  </FieldLabel>
                  <Select
                    value={agents[role] ?? ""}
                    onValueChange={(value) =>
                      setAgents((current) => ({ ...current, [role]: value }))
                    }
                    disabled={!modelOptions.length}
                  >
                    <SelectTrigger id={`agent-${role}`} className="w-full">
                      <SelectValue placeholder="Connect to load models" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        <SelectLabel>Bedrock text models</SelectLabel>
                        {modelOptions.map((model) => (
                          <SelectItem key={model.id} value={model.id}>
                            {model.provider} · {model.name}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </Field>
              ))}
              <Field>
                <FieldLabel htmlFor="aws-credentials">AWS credentials</FieldLabel>
                {credentialsOpen && (
                  <FieldGroup className="gap-2">
                    <Textarea
                      id="aws-credentials"
                      rows={4}
                      wrap="off"
                      autoComplete="off"
                      spellCheck={false}
                      className="min-h-24 font-mono text-xs"
                      value={credentialBlock}
                      onChange={(event) =>
                        setCredentialBlock(event.target.value)
                      }
                      placeholder={
                        'export AWS_ACCESS_KEY_ID="..."\nexport AWS_SECRET_ACCESS_KEY="..."\nexport AWS_SESSION_TOKEN="..."'
                      }
                    />
                    <Field orientation="horizontal">
                      <Button
                        size="sm"
                        onClick={checkAws}
                        disabled={busy === "aws"}
                      >
                        {busy === "aws" ? (
                          <LoaderCircleIcon
                            data-icon="inline-start"
                            className="animate-spin"
                          />
                        ) : (
                          <RadioIcon data-icon="inline-start" />
                        )}
                        Connect
                      </Button>
                    </Field>
                  </FieldGroup>
                )}
              </Field>
            </FieldGroup>
          </CardContent>
        </Card>

        <Card size="sm" className="glass-card">
          <CardContent className="flex flex-col gap-3">
            <Field>
              <FieldLabel htmlFor="user-request">
                User request or human input
              </FieldLabel>
              <Textarea
                id="user-request"
                rows={3}
                value={request}
                onChange={(event) => setRequest(event.target.value)}
                placeholder="Paste a complete request, or respond when a node needs review."
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="request-files" className="sr-only">
                Request attachments
              </FieldLabel>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => requestFileInputRef.current?.click()}
                >
                  <PaperclipIcon data-icon="inline-start" />
                  Attach files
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
                  Up to 10 files / 12 MB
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
            <div className="flex flex-wrap gap-2">
              {execution.execution_id &&
                ["needs_review", "blocked"].includes(execution.status) && (
                  <Button
                    size="sm"
                    onClick={sendInput}
                    disabled={!hasRequestPayload || busy === "message"}
                  >
                    <SendIcon data-icon="inline-start" />
                    Send input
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

        <Card size="sm" className="graph-response glass-card">
          <CardHeader className="pr-4 has-data-[slot=card-action]:grid-cols-[minmax(0,1fr)_auto]">
            <CardTitle className="min-w-0">Live node response</CardTitle>
            {responseEntry && (
              <CardDescription className="min-w-0 break-all">
                {responseEntry.node_id} · attempt {responseEntry.attempt}
              </CardDescription>
            )}
            {execution.status !== "idle" && (
              <CardAction className="mr-1">
                <Badge variant={statusVariant(execution.status)}>
                  {execution.status}
                </Badge>
              </CardAction>
            )}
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
      </div>

      {selectedNode && selectedNodeId && (
        <Card
          key={selectedNodeId}
          size="sm"
          className="graph-inspector glass-card"
        >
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
            <Tabs defaultValue="graph" className="h-full min-h-0 gap-0">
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
                        knowledge: selectedOverlayNode?.knowledge_refs ?? [],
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
        <Card
          key={selectedHookId}
          size="sm"
          className="graph-inspector glass-card"
        >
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
                  value={configuredHooks[selectedHookId] ?? "Not configured"}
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

      <div className="graph-status-panel">
        <p className="graph-package-name">{graphName}</p>
        <div className="graph-legend" aria-hidden="true">
          {["pending", "running", "completed", "needs review"].map(
            (status) => (
              <span key={status}>
                <i className={`legend-dot is-${status.replace(" ", "_")}`} />
                {status}
              </span>
            )
          )}
        </div>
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

function Detail({
  title,
  value,
}: {
  title: string
  value: string
}) {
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
              <Badge key={`${label}-${index}`} variant="secondary" title={label}>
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
