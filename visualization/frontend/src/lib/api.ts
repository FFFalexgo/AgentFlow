import type {
  AwsCheck,
  BedrockCredentials,
  Bootstrap,
  ExecutionSnapshot,
  GraphDocument,
  PolicyDocument,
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
  saveAgents: (agents: Record<string, string | null>) =>
    request<{ agents: Record<string, string | null> }>("/api/agents", {
      method: "PUT",
      body: JSON.stringify({ agents }),
    }),
  startExecution: (
    packagePath: string,
    inputPackagePath: string,
    userRequest: string,
    mode: "simulate" | "live",
    credentials: BedrockCredentials
  ) =>
    request<ExecutionSnapshot>("/api/executions", {
      method: "POST",
      body: JSON.stringify({
        package: packagePath,
        input_package: inputPackagePath,
        user_request: userRequest,
        mode,
        credentials,
      }),
    }),
  execution: () => request<ExecutionSnapshot>("/api/executions/current"),
  sendMessage: (content: string) =>
    request<ExecutionSnapshot>("/api/messages", {
      method: "POST",
      body: JSON.stringify({ content }),
    }),
}
