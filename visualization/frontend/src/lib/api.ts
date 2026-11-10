import type {
  AwsCheck,
  Bootstrap,
  BlockRegistryDocument,
  ExecutionSnapshot,
  GraphDocument,
  PolicyDocument,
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
  blockRegistry: (packagePath: string) =>
    request<BlockRegistryDocument>("/api/registration", {
      method: "POST",
      body: JSON.stringify({ package: packagePath }),
    }),
  checkAws: (credentials: Record<string, string>) =>
    request<AwsCheck>("/api/aws/check", {
      method: "POST",
      body: JSON.stringify({ credentials }),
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
        credentials: settings.awsCredentials,
        agents: Object.fromEntries(
          Object.entries(settings.agents[settings.provider]).map(
            ([role, agent]) => [role, agent.model]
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
