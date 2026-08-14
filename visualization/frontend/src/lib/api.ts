import type {
  AwsCheck,
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  PolicyDocument,
  ModelProvider,
  ProviderSettings,
  RequestDocumentUpload,
  RunRequestPayload,
} from "@/types"

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  })
  const body = (await response.json()) as T & { error?: string }
  if (!response.ok) {
    throw new Error(body.error || `Request failed (${response.status}).`)
  }
  return body
}

export const api = {
  bootstrap: () => request<Bootstrap>("/api/bootstrap"),
  graph: (packagePath: string) =>
    request<GraphDocument>("/api/graph", {
      method: "POST",
      body: JSON.stringify({ package: packagePath }),
    }),
  policy: (packagePath: string) =>
    request<PolicyDocument>("/api/policy", {
      method: "POST",
      body: JSON.stringify({ package: packagePath }),
    }),
  checkProvider: (
    provider: ModelProvider,
    credentials: Record<string, string>
  ) =>
    request<AwsCheck>("/api/providers/check", {
      method: "POST",
      body: JSON.stringify({
        provider,
        credentials,
      }),
    }),
  startExecution: (
    packagePath: string,
    runRequest: RunRequestPayload,
    mode: "simulate" | "live",
    settings: ProviderSettings,
    recordModelCalls: boolean
  ) =>
    request<ExecutionSnapshot>("/api/executions", {
      method: "POST",
      body: JSON.stringify({
        package: packagePath,
        request: runRequest,
        mode,
        provider: settings.provider,
        credentials:
          settings.provider === "aws"
            ? settings.awsCredentials
            : settings.provider === "openrouter"
              ? { api_key: settings.openrouterApiKey }
              : {},
        agents: Object.fromEntries(
          Object.entries(settings.agents[settings.provider]).map(
            ([role, agent]) => [role, agent.model]
          )
        ),
        reasoning: Object.fromEntries(
          Object.entries(settings.agents[settings.provider]).map(
            ([role, agent]) => [role, agent.reasoning]
          )
        ),
        record_model_calls: recordModelCalls,
      }),
    }),
  execution: () => request<ExecutionSnapshot>("/api/executions/current"),
  sendMessage: (content: string, documents: RequestDocumentUpload[]) =>
    request<ExecutionSnapshot>("/api/messages", {
      method: "POST",
      body: JSON.stringify({ content, documents }),
    }),
}
