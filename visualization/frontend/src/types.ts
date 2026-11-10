export type PackageSummary = {
  path: string
  graph_id: string
  policy_id: string
  version: string
  review_only: boolean
}

export type AwsDiagnostics = {
  region: string | null
  endpoint_host: string | null
  credential_source: string
  status: string
}

export type Bootstrap = {
  packages: PackageSummary[]
  aws: AwsDiagnostics
  provider: ModelProvider
  agents: Record<string, ProviderAgentSettings>
  providerAgents: Record<ModelProvider, Record<string, ProviderAgentSettings>>
}

export type ModelProvider = "aws"

export type ProviderAgentSettings = {
  model: string
  reasoning: string | null
}

export type ProviderSettings = {
  provider: ModelProvider
  agents: Record<ModelProvider, Record<string, ProviderAgentSettings>>
  awsCredentials: BedrockCredentials
  connections: Record<ModelProvider, ProviderConnection>
}

export type ProviderConnection = {
  status: "not_tested" | "checking" | "ready" | "failed"
  models: ModelSummary[]
  error: string | null
}

export type NodeControl = {
  on_missing_input: string
  on_invalid_output: string
  on_error: string
  max_attempts: number
}

export type GraphNode = {
  title: string
  category: string
  prompt: string
  result_requirement: string
  policy_refs: PolicyRef[]
  knowledge_refs: Array<Record<string, string>>
  skills: Array<Record<string, unknown> | string>
  control: NodeControl
  next?: string[]
  branches?: Record<string, { description: string; next: string[] }>
}

export type PolicyRef = {
  source_id: string
  segment_id: string
  block_refs?: string[]
}

export type OverlayNode = {
  guidance?: string
  knowledge_refs?: Array<Record<string, string>>
  skills?: Array<Record<string, unknown> | string>
  hooks?: Partial<Record<NodeHookPhase, string>>
}

export type HookPhase = "pre_run" | "post_run"

export type NodeHookPhase = "pre_node" | "post_node"

export type GraphDocument = {
  graph_metadata: {
    graph_id: string
    graph_version: string
    policy_id: string
    lifecycle_status: string
  }
  policy_sources: Record<
    string,
    {
      title: string
      version: string
      uri: string
    }
  >
  entry_nodes: string[]
  nodes: Record<string, GraphNode>
  overlay: {
    overlay_metadata: {
      overlay_id: string
      version: string
    }
    graph_guidance?: string
    hooks?: Partial<Record<HookPhase, string>>
    nodes: Record<string, OverlayNode>
  } | null
  package: {
    path: string
    graph_hash: string
    has_overlay: boolean
    review_only: boolean
    resources: ResourceSummary[]
  }
}

export type ResourceSummary = {
  path: string
  size: number
}

export type HistoryEntry = {
  node_id: string
  attempt: number
  status: string
  started_at: string
  completed_at: string
  result: Record<string, unknown> | null
  agent_record: {
    provider?: string
    model_id?: string
  } | null
  usage?: Usage | null
  errors: Array<{ code: string; message: string }>
  next_nodes: string[]
}

export type HookHistoryEntry = {
  phase: HookPhase | NodeHookPhase
  node_id: string | null
  node_attempt: number | null
  hook_class: string
  attempt: number
  status: string
  started_at: string
  completed_at: string
  result: { summary?: string; memory?: string | null } | null
  agent_record: {
    provider?: string
    model_id?: string
  } | null
  usage?: Usage | null
  errors: Array<{ code: string; message: string }>
}

export type Usage = {
  model_call_count?: number
  tool_call_counts?: Record<string, number>
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  model_latency_ms: number
}

export type ExecutionSnapshot = {
  execution_id: string | null
  status: string
  current_node_id: string | null
  current_hook_id: string | null
  history: HistoryEntry[]
  hook_history: HookHistoryEntry[]
  usage: Usage | null
  current_usage: Usage | null
  record_model_calls?: boolean
  messages: Array<{
    role: string
    content: string
    received_at: string
    documents?: RequestDocumentSummary[]
  }>
  request?: {
    copy_user_docs: boolean
    documents: RequestDocumentSummary[]
  } | null
  error?: string | null
  mode?: string
  started_at?: string
  completed_at?: string | null
}

export type ModelSummary = {
  id: string
  name: string
  provider: string
  streaming: boolean
  reasoning_efforts: string[]
}

export type BedrockCredentials = {
  access_key_id: string
  secret_access_key: string
  session_token: string
}

export type RequestDocumentUpload = {
  name: string
  media_type: string
  content_base64: string
}

export type RequestDocumentSummary = {
  name: string
  media_type: string
  size: number
  path?: string
}

export type RunRequestPayload = {
  text: string
  copy_user_docs: boolean
  documents: RequestDocumentUpload[]
}

export type AwsCheck = {
  status: string
  provider: ModelProvider
  aws?: AwsDiagnostics
  models: ModelSummary[]
  error: string | null
}

export type PolicyDocument = {
  package: string
  title: string
  source: string
  content: string
}

export type PolicyBlock = {
  block_id: string
  order: number
  text: string
  classification?: "info"
  section_covered: {
    heading: string
    line_range: { start: number; end: number }
  }
}

export type BlockRegistryDocument = PolicyDocument & {
  status: string
  review_reasons: string[]
  blocks: PolicyBlock[]
}
