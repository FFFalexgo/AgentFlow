import type {
  AwsCheck,
  BedrockCredentials,
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  PolicyDocument,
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
  checkAws: (credentials: BedrockCredentials) =>
    request<AwsCheck>("/api/aws/check", {
      method: "POST",
      body: JSON.stringify({ credentials }),
    }),
  startExecution: (
    packagePath: string,
    runRequest: RunRequestPayload,
    mode: "simulate" | "live",
    credentials: BedrockCredentials,
    agents: Record<string, string | null>,
    recordModelCalls: boolean
  ) =>
    request<ExecutionSnapshot>("/api/executions", {
      method: "POST",
      body: JSON.stringify({
        package: packagePath,
        request: runRequest,
        mode,
        credentials,
        agents,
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
