import { useCallback, useEffect, useMemo, useState } from "react"
import {
  CloudIcon,
  LoaderCircleIcon,
  NetworkIcon,
  PlayIcon,
  RadioIcon,
  SaveIcon,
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
import { api } from "@/lib/api"
import type {
  BedrockCredentials,
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  ModelSummary,
} from "@/types"

const idleExecution: ExecutionSnapshot = {
  execution_id: null,
  status: "idle",
  current_node_id: null,
  history: [],
  messages: [],
}

const emptyCredentials: BedrockCredentials = {
  access_key_id: "",
  secret_access_key: "",
  session_token: "",
}

const RUNTIME_REQUEST_ONLY = "__runtime_request_only__"

type GraphPageProps = {
  bootstrap: Bootstrap
  packagePath: string
  onPackageChange: (path: string) => void
}

function statusVariant(status: string) {
  if (["failed", "blocked"].includes(status)) return "destructive" as const
  if (["ready", "completed", "running"].includes(status)) return "default" as const
  return "outline" as const
}

function JsonValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <p className="text-xs text-muted-foreground">No response recorded.</p>
  }
  return (
    <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded-lg border bg-background/70 p-3 font-mono text-xs leading-relaxed">
      {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
    </pre>
  )
}

export function GraphPage({ bootstrap, packagePath, onPackageChange }: GraphPageProps) {
  const [graph, setGraph] = useState<GraphDocument | null>(null)
  const [execution, setExecution] = useState<ExecutionSnapshot>(idleExecution)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [inputPackagePath, setInputPackagePath] = useState("")
  const [request, setRequest] = useState("")
  const [credentials, setCredentials] = useState(emptyCredentials)
  const [agents, setAgents] = useState(bootstrap.agents)
  const [models, setModels] = useState<ModelSummary[]>([])
  const [awsStatus, setAwsStatus] = useState(bootstrap.aws.status)
  const [busy, setBusy] = useState<string | null>(null)

  const loadGraph = useCallback(async () => {
    if (!packagePath) return
    setBusy("graph")
    try {
      setGraph(await api.graph(packagePath))
      setSelectedNodeId(null)
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }, [packagePath])

  useEffect(() => {
    if (!packagePath) return
    let active = true
    api.graph(packagePath)
      .then((document) => {
        if (active) setGraph(document)
      })
      .catch((error: Error) => toast.error(error.message))
    return () => {
      active = false
    }
  }, [packagePath])

  useEffect(() => {
    if (!execution.execution_id || !["starting", "running"].includes(execution.status)) {
      return
    }
    const timer = window.setInterval(() => {
      api.execution().then(setExecution).catch(() => undefined)
    }, 600)
    return () => window.clearInterval(timer)
  }, [execution.execution_id, execution.status])

  const selectedNode = selectedNodeId && graph ? graph.nodes[selectedNodeId] : null
  const selectedHistory = useMemo(
    () =>
      execution.history
        .filter((entry) => entry.node_id === selectedNodeId)
        .at(-1) ?? null,
    [execution.history, selectedNodeId]
  )
  const responseEntry = selectedHistory ?? execution.history.at(-1) ?? null
  const running = ["starting", "running"].includes(execution.status)
  const selectedPackage = bootstrap.packages.find((item) => item.path === packagePath)
  const inputPackages = bootstrap.input_packages.filter(
    (item) => item.policy_id === selectedPackage?.policy_id
  )

  async function checkAws() {
    setBusy("aws")
    setAwsStatus("checking")
    try {
      const result = await api.checkAws(credentials)
      setModels(result.models)
      setAwsStatus(result.status)
      if (result.status === "ready") {
        toast.success(`${result.models.length} Bedrock text models available.`)
      } else {
        toast.error(result.error || "Bedrock connection failed.")
      }
    } catch (error) {
      setAwsStatus("failed")
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  async function saveModels() {
    setBusy("models")
    try {
      const result = await api.saveAgents(agents)
      setAgents(result.agents)
      toast.success("Agent model configuration saved.")
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  async function run(mode: "simulate" | "live") {
    setBusy(mode)
    try {
      const snapshot = await api.startExecution(
        packagePath,
        inputPackagePath,
        request,
        mode,
        credentials
      )
      setExecution(snapshot)
      toast.success(mode === "live" ? "Live execution started." : "Preview started.")
    } catch (error) {
      toast.error((error as Error).message)
    } finally {
      setBusy(null)
    }
  }

  async function sendInput() {
    setBusy("message")
    try {
      setExecution(await api.sendMessage(request))
      setRequest("")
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
      modelOptions.unshift({ id: modelId, name: modelId, provider: "Configured", streaming: false })
    }
  })

  return (
    <main className="graph-workspace">
      {graph ? (
        <GraphCanvas
          graph={graph}
          execution={execution}
          selectedNodeId={selectedNodeId}
          onSelectNode={setSelectedNodeId}
        />
      ) : (
        <div className="flex h-full items-center justify-center text-muted-foreground">
          <NetworkIcon />
          <span className="ml-2 text-sm">Select a graph package</span>
        </div>
      )}

      <div className="graph-controls">
        <Card size="sm" className="glass-card">
          <CardHeader>
            <CardTitle>Graph package</CardTitle>
            <CardDescription>Select a validated JSON DAG.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <Select
              value={packagePath}
              onValueChange={(value) => {
                if (!value) return
                setInputPackagePath("")
                onPackageChange(value)
              }}
            >
              <SelectTrigger className="w-full" aria-label="Graph package">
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
            <Field>
              <FieldLabel htmlFor="execution-input">Execution input</FieldLabel>
              <Select
                value={inputPackagePath || RUNTIME_REQUEST_ONLY}
                onValueChange={(value) => {
                  if (!value) return
                  setInputPackagePath(value === RUNTIME_REQUEST_ONLY ? "" : value)
                }}
              >
                <SelectTrigger id="execution-input" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectLabel>{selectedPackage?.policy_id ?? "Policy inputs"}</SelectLabel>
                    <SelectItem value={RUNTIME_REQUEST_ONLY}>Runtime request only</SelectItem>
                    {inputPackages.map((item) => (
                      <SelectItem key={item.path} value={item.path}>
                        {item.name}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
            <div className="flex items-center gap-2">
              <Button size="sm" onClick={loadGraph} disabled={!packagePath || busy === "graph"}>
                {busy === "graph" ? (
                  <LoaderCircleIcon data-icon="inline-start" className="animate-spin" />
                ) : (
                  <NetworkIcon data-icon="inline-start" />
                )}
                Load graph
              </Button>
              {graph && <Badge variant="outline">{Object.keys(graph.nodes).length} nodes</Badge>}
            </div>
          </CardContent>
        </Card>

        <Card size="sm" className="glass-card">
          <CardHeader>
            <CardTitle>AWS control</CardTitle>
            <CardDescription>
              {bootstrap.aws.region ?? "No region"} · credentials stay in this session
            </CardDescription>
            <CardAction>
              <Badge variant={statusVariant(awsStatus)}>{awsStatus.replaceAll("_", " ")}</Badge>
            </CardAction>
          </CardHeader>
          <CardContent>
            <FieldGroup className="gap-3">
              {Object.keys(agents).map((role) => (
                <Field key={role}>
                  <FieldLabel htmlFor={`agent-${role}`}>{role} model</FieldLabel>
                  <Select
                    value={agents[role] ?? ""}
                    onValueChange={(value) => setAgents((current) => ({ ...current, [role]: value }))}
                    disabled={!modelOptions.length}
                  >
                    <SelectTrigger id={`agent-${role}`} className="w-full">
                      <SelectValue placeholder="Test connection to load models" />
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
                <FieldLabel htmlFor="aws-access-key">AWS access key ID</FieldLabel>
                <Input
                  id="aws-access-key"
                  type="password"
                  autoComplete="off"
                  value={credentials.access_key_id}
                  onChange={(event) =>
                    setCredentials((current) => ({ ...current, access_key_id: event.target.value }))
                  }
                  placeholder="Uses default credential chain when empty"
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="aws-secret-key">AWS secret access key</FieldLabel>
                <Input
                  id="aws-secret-key"
                  type="password"
                  autoComplete="off"
                  value={credentials.secret_access_key}
                  onChange={(event) =>
                    setCredentials((current) => ({ ...current, secret_access_key: event.target.value }))
                  }
                  placeholder="Session only"
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="aws-session-token">Session token (optional)</FieldLabel>
                <Input
                  id="aws-session-token"
                  type="password"
                  autoComplete="off"
                  value={credentials.session_token}
                  onChange={(event) =>
                    setCredentials((current) => ({ ...current, session_token: event.target.value }))
                  }
                />
              </Field>
              <div className="flex gap-2">
                <Button variant="outline" size="sm" onClick={checkAws} disabled={busy === "aws"}>
                  {busy === "aws" ? (
                    <LoaderCircleIcon data-icon="inline-start" className="animate-spin" />
                  ) : (
                    <RadioIcon data-icon="inline-start" />
                  )}
                  Test connection
                </Button>
                <Button size="sm" onClick={saveModels} disabled={busy === "models"}>
                  <SaveIcon data-icon="inline-start" />
                  Save
                </Button>
              </div>
            </FieldGroup>
          </CardContent>
        </Card>

        <Card size="sm" className="graph-response glass-card">
        <CardHeader>
          <CardTitle>Node response & user request</CardTitle>
          <CardDescription>
            {responseEntry ? `${responseEntry.node_id} · attempt ${responseEntry.attempt}` : "No node response yet"}
          </CardDescription>
          <CardAction>
            <Badge variant={statusVariant(execution.status)}>{execution.status}</Badge>
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <JsonValue value={responseEntry?.result ?? responseEntry?.errors?.[0]?.message} />
          <Field>
            <FieldLabel htmlFor="user-request">User request or human input</FieldLabel>
            <Textarea
              id="user-request"
              rows={3}
              value={request}
              onChange={(event) => setRequest(event.target.value)}
              placeholder="Paste a complete request, or respond when a node needs review."
            />
          </Field>
          <div className="flex flex-wrap gap-2">
            {execution.execution_id && ["needs_review", "blocked"].includes(execution.status) && (
              <Button size="sm" onClick={sendInput} disabled={!request.trim() || busy === "message"}>
                <SendIcon data-icon="inline-start" />
                Send input
              </Button>
            )}
            <Button size="sm" onClick={() => run("simulate")} disabled={!request.trim() || running}>
              <PlayIcon data-icon="inline-start" />
              Preview
            </Button>
            <Button variant="outline" size="sm" onClick={() => run("live")} disabled={!request.trim() || running}>
              <CloudIcon data-icon="inline-start" />
              Run live
            </Button>
          </div>
        </CardContent>
        </Card>
      </div>

      {selectedNode && selectedNodeId && (
        <Card size="sm" className="graph-inspector glass-card">
          <CardHeader className="border-b">
            <CardTitle>{selectedNode.title}</CardTitle>
            <CardDescription className="font-mono text-[11px]">{selectedNodeId}</CardDescription>
            <CardAction>
              <Button variant="ghost" size="icon-sm" onClick={() => setSelectedNodeId(null)} aria-label="Close node details">
                <XIcon data-icon="inline-start" />
              </Button>
            </CardAction>
          </CardHeader>
          <CardContent className="min-h-0 flex-1 p-0">
            <ScrollArea className="h-full">
              <div className="flex flex-col gap-5 p-4">
                <div className="flex flex-wrap gap-2">
                  <Badge>{selectedNode.category}</Badge>
                  <Badge variant={statusVariant(selectedHistory?.status ?? "pending")}>
                    {execution.current_node_id === selectedNodeId ? "running" : selectedHistory?.status ?? "pending"}
                  </Badge>
                  {selectedHistory?.agent_record?.model && (
                    <Badge variant="outline">{selectedHistory.agent_record.model}</Badge>
                  )}
                </div>
                <Detail title="Prompt" value={selectedNode.prompt} />
                <Detail title="Required output" value={selectedNode.result_requirement} />
                {selectedNode.guidance && <Detail title="Guidance" value={selectedNode.guidance} />}
                <Detail title="Control" value={JSON.stringify(selectedNode.control, null, 2)} mono />
                <Detail
                  title="References"
                  value={JSON.stringify(
                    {
                      policy: selectedNode.policy_refs,
                      knowledge: selectedNode.knowledge_refs,
                      skills: selectedNode.skills,
                    },
                    null,
                    2
                  )}
                  mono
                />
                <div>
                  <p className="mb-2 text-xs font-medium uppercase tracking-wider text-muted-foreground">Latest response</p>
                  <JsonValue value={selectedHistory?.result ?? selectedHistory?.errors} />
                </div>
              </div>
            </ScrollArea>
          </CardContent>
        </Card>
      )}

      <div className="graph-legend" aria-hidden="true">
        {['pending', 'running', 'completed', 'needs review'].map((status) => (
          <span key={status}><i className={`legend-dot is-${status.replace(' ', '_')}`} />{status}</span>
        ))}
      </div>
    </main>
  )
}

function Detail({ title, value, mono = false }: { title: string; value: string; mono?: boolean }) {
  return (
    <section>
      <p className="mb-1.5 text-xs font-medium uppercase tracking-wider text-muted-foreground">{title}</p>
      <p className={mono ? "whitespace-pre-wrap font-mono text-xs leading-relaxed" : "text-sm leading-relaxed"}>{value}</p>
    </section>
  )
}
