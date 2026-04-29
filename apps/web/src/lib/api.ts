import type {
  AnalysisRequest,
  AnalysisResult,
  RepairActionRequest,
  RepairSession,
  RepairSessionListItem,
  RepairSessionRequest,
  RunSummary,
  SemanticHealthSnapshot,
} from "./types";

const configuredBase = import.meta.env.VITE_API_URL;
const BASE_CANDIDATES = configuredBase
  ? [configuredBase]
  : ["http://localhost:12378", "http://127.0.0.1:12378"];

function networkErrorMessage(error: unknown): string {
  if (error instanceof TypeError) {
    return `网络错误：无法连接后端。已尝试：${BASE_CANDIDATES.join(", ")}。请先启动 API 服务（uvicorn，端口 12378）。`;
  }
  return error instanceof Error ? error.message : "未知网络错误。";
}

async function fetchWithFallback(path: string, init?: RequestInit): Promise<Response> {
  let lastError: unknown;
  for (const base of BASE_CANDIDATES) {
    try {
      const response = await fetch(`${base}${path}`, init);
      return response;
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError instanceof Error ? lastError : new TypeError("Backend unreachable");
}

export async function checkHealth(): Promise<{ status: string }> {
  try {
    const response = await fetchWithFallback("/health");
    if (!response.ok) {
      throw new Error("后端健康检查失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function checkSemanticHealth(probe = false): Promise<SemanticHealthSnapshot> {
  try {
    const suffix = probe ? "?probe=true" : "";
    const response = await fetchWithFallback(`/api/semantic-health${suffix}`);
    if (!response.ok) {
      throw new Error("语义服务健康检查失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function submitAnalysis(payload: AnalysisRequest): Promise<string> {
  try {
    const response = await fetchWithFallback("/api/analysis/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("提交分析任务失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function submitRepairSession(payload: RepairSessionRequest): Promise<string> {
  try {
    const response = await fetchWithFallback("/api/repair-sessions/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("提交修复任务失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function getTaskStatus(taskId: string): Promise<any> {
  try {
    const response = await fetchWithFallback(`/api/tasks/${taskId}`);
    if (!response.ok) {
      throw new Error("查询任务状态失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function runAnalysis(payload: AnalysisRequest): Promise<AnalysisResult> {
  try {
    const response = await fetchWithFallback("/api/analysis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      try {
        const json = await response.json();
        if (json?.code && json?.message) {
          throw new Error(`${json.message} [${json.code}]`);
        }
      } catch {
        const error = await response.text();
        throw new Error(error || "分析失败。");
      }
      throw new Error("分析失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function listRuns(limit = 20): Promise<RunSummary[]> {
  try {
    const response = await fetchWithFallback(`/api/runs?limit=${limit}`);
    if (!response.ok) {
      throw new Error("加载分析历史失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function getRun(runId: string): Promise<AnalysisResult> {
  try {
    const response = await fetchWithFallback(`/api/runs/${runId}`);
    if (!response.ok) {
      throw new Error("加载分析详情失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function deleteRun(runId: string): Promise<void> {
  try {
    const response = await fetchWithFallback(`/api/runs/${runId}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("删除分析记录失败。");
    }
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function createRepairSession(payload: RepairSessionRequest): Promise<RepairSession> {
  try {
    const response = await fetchWithFallback("/api/repair-sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const error = await response.text();
      throw new Error(error || "创建修复会话失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function listRepairSessions(limit = 20): Promise<RepairSessionListItem[]> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions?limit=${limit}`);
    if (!response.ok) {
      throw new Error("加载修复会话失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function getRepairSession(sessionId: string): Promise<RepairSession> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}`);
    if (!response.ok) {
      throw new Error("加载修复会话详情失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function deleteRepairSession(sessionId: string): Promise<void> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw new Error("删除修复会话失败。");
    }
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function cancelRepairSession(sessionId: string): Promise<RepairSession> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}/cancel`, {
      method: "POST",
    });
    if (!response.ok) {
      const error = await response.text();
      throw new Error(error || "结束修复会话失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function approveRepairProposal(sessionId: string, payload: RepairActionRequest): Promise<RepairSession> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}/approve-and-continue`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const error = await response.text();
      throw new Error(error || "确认修复补丁失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function submitApproveProposal(sessionId: string, payload: RepairActionRequest): Promise<string> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}/approve-submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("提交 Patch 确认任务失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function rejectRepairProposal(sessionId: string, payload: RepairActionRequest): Promise<RepairSession> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const error = await response.text();
      throw new Error(error || "拒绝修复补丁失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function manualEditAndContinue(sessionId: string, payload: RepairActionRequest): Promise<RepairSession> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}/manual-edit-and-continue`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      const error = await response.text();
      throw new Error(error || "继续修复会话失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}

export async function submitManualEdit(sessionId: string, payload: RepairActionRequest): Promise<string> {
  try {
    const response = await fetchWithFallback(`/api/repair-sessions/${sessionId}/manual-submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new Error("提交手动编辑任务失败。");
    }
    return response.json();
  } catch (error) {
    throw new Error(networkErrorMessage(error));
  }
}
