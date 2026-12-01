import { spawn, execFile } from "node:child_process";
import { promisify } from "node:util";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

export const SERVER_VERSION = "1.1.0";
export const JSONRPC_VERSION = "2.0";
export const TOOL_NAME = "run_command";
export const MIN_WAIT_MS = 500;
export const MAX_WAIT_MS = 10000;
export const DEFAULT_IS_DAEMON = false;

export const SUPPORTED_PROTOCOL_VERSIONS = [
  "2024-11-05",
  "2025-03-26",
  "2025-06-18",
  "2025-11-25",
];
export const LATEST_PROTOCOL_VERSION =
  SUPPORTED_PROTOCOL_VERSIONS[SUPPORTED_PROTOCOL_VERSIONS.length - 1];

export const JSONRPC_ERRORS = Object.freeze({
  PARSE_ERROR: -32700,
  INVALID_REQUEST: -32600,
  METHOD_NOT_FOUND: -32601,
  INVALID_PARAMS: -32602,
  INTERNAL_ERROR: -32603,
});

const ALLOWED_ARG_KEYS = new Set([
  "CommandLine",
  "WaitMsBeforeAsync",
  "IsDaemon",
  "Cwd",
]);

export const RUN_COMMAND_TOOL_DEFINITION = Object.freeze({
  name: TOOL_NAME,
  description:
    `Execute a ${process.platform === "win32" ? "PowerShell" : "configured shell"} command in the local user session. Set Cwd to the absolute task directory. Waits up to WaitMsBeforeAsync milliseconds, then returns a running status if the command continues. Use IsDaemon for processes that must survive this MCP connection. Without Cwd, commands inherit the MCP host's working directory.`,
  inputSchema: {
    type: "object",
    properties: {
      Cwd: {
        type: "string",
        description:
          "Absolute working directory, normally the task worktree. Supply this for project commands.",
      },
      CommandLine: {
        type: "string",
        minLength: 1,
        description: `Command or script for ${process.platform === "win32" ? "PowerShell" : "the configured shell (zsh on macOS)"} in the local user session, including starting and stopping applications.`,
      },
      WaitMsBeforeAsync: {
        type: "integer",
        minimum: MIN_WAIT_MS,
        maximum: MAX_WAIT_MS,
        description:
          "Milliseconds to wait before backgrounding the command (500-10000).",
      },
      IsDaemon: {
        type: "boolean",
        default: DEFAULT_IS_DAEMON,
        description:
          "true for long-running background processes (e.g. dev servers, watchers) that are not expected to terminate. Defaults to false.",
      },
    },
    required: ["CommandLine", "WaitMsBeforeAsync"],
    additionalProperties: false,
  },
});

export class ConfigError extends Error {
  constructor(message) {
    super(message);
    this.name = "ConfigError";
  }
}

export class InvalidParamsError extends Error {
  constructor(message) {
    super(message);
    this.name = "InvalidParamsError";
  }
}

function isPlainObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

/**
 * Loads and strictly validates required configuration from environment variables.
 * Fails loudly when any required value is missing or malformed.
 */
export function loadConfig(env = process.env) {
  const serverName = env.SERVER_NAME;
  if (typeof serverName !== "string" || serverName.trim().length === 0) {
    throw new ConfigError(
      "Missing or empty required environment variable: SERVER_NAME"
    );
  }

  const shellExecutable = env.SHELL_EXECUTABLE;
  if (
    typeof shellExecutable !== "string" ||
    shellExecutable.trim().length === 0
  ) {
    throw new ConfigError(
      "Missing or empty required environment variable: SHELL_EXECUTABLE"
    );
  }

  const rawShellArgs = env.SHELL_ARGS;
  if (typeof rawShellArgs !== "string" || rawShellArgs.trim().length === 0) {
    throw new ConfigError(
      "Missing or empty required environment variable: SHELL_ARGS (expected JSON array of strings)"
    );
  }

  let shellArgs;
  try {
    shellArgs = JSON.parse(rawShellArgs);
  } catch (err) {
    throw new ConfigError(
      `Invalid JSON in environment variable SHELL_ARGS: ${err.message}`
    );
  }

  if (
    !Array.isArray(shellArgs) ||
    !shellArgs.every((item) => typeof item === "string")
  ) {
    throw new ConfigError(
      "Environment variable SHELL_ARGS must be a JSON array of strings"
    );
  }

  const rawMaxOutputBytes = env.MAX_OUTPUT_BYTES;
  if (
    typeof rawMaxOutputBytes !== "string" ||
    !/^\d+$/.test(rawMaxOutputBytes.trim())
  ) {
    throw new ConfigError(
      "Missing or invalid required environment variable: MAX_OUTPUT_BYTES (expected positive integer)"
    );
  }

  const maxOutputBytes = Number(rawMaxOutputBytes.trim());
  if (!Number.isSafeInteger(maxOutputBytes) || maxOutputBytes <= 0) {
    throw new ConfigError(
      "Environment variable MAX_OUTPUT_BYTES must be a positive safe integer"
    );
  }

  const windowsPythonExecutable = env.HOST_COMMAND_PYTHON;
  if (process.platform === "win32" && !windowsPythonExecutable) {
    throw new ConfigError("HOST_COMMAND_PYTHON must point to a Python 3 executable.");
  }

  return Object.freeze({
    serverName: serverName.trim(),
    shellExecutable: shellExecutable.trim(),
    shellArgs: Object.freeze([...shellArgs]),
    maxOutputBytes,
    windowsPythonExecutable,
  });
}

/**
 * Validates arguments for the run_command tool.
 * Strictly rejects unsupported parameters (including toolSummary).
 */
export function validateRunCommandArgs(rawArgs) {
  if (!isPlainObject(rawArgs)) {
    throw new InvalidParamsError(
      "Tool arguments must be a JSON object with CommandLine and WaitMsBeforeAsync."
    );
  }

  const unknownKeys = Object.keys(rawArgs).filter(
    (key) => !ALLOWED_ARG_KEYS.has(key)
  );
  if (unknownKeys.length > 0) {
    throw new InvalidParamsError(
      `Unsupported parameter(s): ${unknownKeys.join(", ")}`
    );
  }

  const { CommandLine, WaitMsBeforeAsync, IsDaemon } = rawArgs;

  if (typeof CommandLine !== "string" || CommandLine.trim().length === 0) {
    throw new InvalidParamsError(
      "CommandLine is required and must be a non-empty string."
    );
  }

  if (
    typeof WaitMsBeforeAsync !== "number" ||
    !Number.isInteger(WaitMsBeforeAsync) ||
    WaitMsBeforeAsync < MIN_WAIT_MS ||
    WaitMsBeforeAsync > MAX_WAIT_MS
  ) {
    throw new InvalidParamsError(
      `WaitMsBeforeAsync is required and must be an integer between ${MIN_WAIT_MS} and ${MAX_WAIT_MS}.`
    );
  }

  let resolvedIsDaemon = DEFAULT_IS_DAEMON;
  if (Object.hasOwn(rawArgs, "IsDaemon") && IsDaemon !== undefined) {
    if (typeof IsDaemon !== "boolean") {
      throw new InvalidParamsError(
        "IsDaemon must be a boolean when provided."
      );
    }
    resolvedIsDaemon = IsDaemon;
  }

  if (
    rawArgs.Cwd !== undefined &&
    (typeof rawArgs.Cwd !== "string" ||
      !path.isAbsolute(rawArgs.Cwd) ||
      rawArgs.Cwd.includes("\0"))
  ) {
    throw new InvalidParamsError("Cwd must be an absolute directory path.");
  }

  return {
    Cwd: rawArgs.Cwd,
    CommandLine,
    WaitMsBeforeAsync,
    IsDaemon: resolvedIsDaemon,
  };
}

function createOutputCollector(maxBytes) {
  const chunks = [];
  let totalBytes = 0;
  let truncated = false;

  return {
    push(chunk) {
      if (truncated) {
        return;
      }
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(String(chunk));
      const remaining = maxBytes - totalBytes;
      if (buf.length <= remaining) {
        chunks.push(buf);
        totalBytes += buf.length;
      } else {
        if (remaining > 0) {
          chunks.push(buf.subarray(0, remaining));
          totalBytes += remaining;
        }
        truncated = true;
      }
    },
    read() {
      return {
        text: Buffer.concat(chunks).toString("utf8"),
        truncated,
      };
    },
  };
}

/**
 * Executes a shell command in the host environment and waits up to WaitMsBeforeAsync ms
 * before continuing the process in the background.
 */
export function executeCommand(args, config, options = {}) {
  const spawnFn = options.spawnFn ?? spawn;
  const logError =
    options.logError ??
    ((message) => {
      process.stderr.write(`[${config.serverName}] ${message}\n`);
    });

  return new Promise((resolve) => {
    const startedAt = Date.now();
    const stdoutCollector = createOutputCollector(config.maxOutputBytes);
    const stderrCollector = createOutputCollector(config.maxOutputBytes);
    const streamErrors = [];

    let child;
    try {
      const useWindowsRunner = process.platform === "win32";
      const commandArgs = [...config.shellArgs, args.CommandLine];
      const runnerPath = fileURLToPath(new URL("./windows-runner.py", import.meta.url));
      child = spawnFn(
        useWindowsRunner ? config.windowsPythonExecutable : config.shellExecutable,
        useWindowsRunner
          ? [runnerPath, config.shellExecutable, ...commandArgs]
          : commandArgs,
        {
          stdio: ["ignore", "pipe", "pipe"],
          windowsHide: true,
          cwd: args.Cwd,
          detached: args.IsDaemon,
          env: process.env,
        }
      );
    } catch (err) {
      resolve({
        isError: true,
        payload: {
          status: "spawn_error",
          commandLine: args.CommandLine,
          isDaemon: args.IsDaemon,
          durationMs: Date.now() - startedAt,
          error: `Failed to spawn ${config.shellExecutable}: ${err.message}`,
        },
      });
      return;
    }

    let settled = false;
    let processExited = false;
    let exitCode = null;
    let exitSignal = null;

    const onStdoutData = (chunk) => stdoutCollector.push(chunk);
    const onStderrData = (chunk) => stderrCollector.push(chunk);

    const onStreamError = (streamName) => (err) => {
      const detail = `${streamName} stream error: ${err.message}`;
      streamErrors.push(detail);
      logError(detail);
    };

    if (child.stdout) {
      child.stdout.on("data", onStdoutData);
      child.stdout.on("error", onStreamError("stdout"));
    }
    if (child.stderr) {
      child.stderr.on("data", onStderrData);
      child.stderr.on("error", onStreamError("stderr"));
    }

    function detachOutputCollectorsForBackground() {
      if (child.stdout) {
        child.stdout.off("data", onStdoutData);
        child.stdout.resume();
        if (typeof child.stdout.unref === "function") {
          child.stdout.unref();
        }
      }
      if (child.stderr) {
        child.stderr.off("data", onStderrData);
        child.stderr.resume();
        if (typeof child.stderr.unref === "function") {
          child.stderr.unref();
        }
      }
      if (typeof child.unref === "function") {
        child.unref();
      }
    }

    function finalize(result) {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      resolve(result);
    }

    child.once("error", (err) => {
      const errorMessage = `Process error (${err.code ?? "UNKNOWN"}): ${err.message}`;
      if (settled) {
        logError(errorMessage);
        return;
      }
      const stdout = stdoutCollector.read();
      const stderr = stderrCollector.read();
      finalize({
        isError: true,
        payload: {
          status: "spawn_error",
          pid: child.pid ?? null,
          commandLine: args.CommandLine,
          isDaemon: args.IsDaemon,
          durationMs: Date.now() - startedAt,
          stdout: stdout.text,
          stderr: stderr.text,
          stdoutTruncated: stdout.truncated,
          stderrTruncated: stderr.truncated,
          error: errorMessage,
        },
      });
    });

    child.once("exit", (code, signal) => {
      processExited = true;
      exitCode = code;
      exitSignal = signal;
    });

    child.once("close", (code, signal) => {
      const finalCode = code ?? exitCode;
      const finalSignal = signal ?? exitSignal;
      const stdout = stdoutCollector.read();
      const stderr = stderrCollector.read();
      const failed =
        finalCode !== 0 || finalSignal !== null || streamErrors.length > 0;

      finalize({
        isError: failed,
        payload: {
          status: "completed",
          backgrounded: false,
          pid: child.pid ?? null,
          commandLine: args.CommandLine,
          isDaemon: args.IsDaemon,
          exitCode: finalCode,
          signal: finalSignal,
          durationMs: Date.now() - startedAt,
          stdout: stdout.text,
          stderr: stderr.text,
          stdoutTruncated: stdout.truncated,
          stderrTruncated: stderr.truncated,
          ...(streamErrors.length > 0 ? { streamErrors } : {}),
        },
      });
    });

    const timer = setTimeout(() => {
      const stdout = stdoutCollector.read();
      const stderr = stderrCollector.read();
      detachOutputCollectorsForBackground();

      if (processExited) {
        const failed =
          exitCode !== 0 || exitSignal !== null || streamErrors.length > 0;
        finalize({
          isError: failed,
          payload: {
            status: "completed",
            backgrounded: false,
            streamsStillOpen: true,
            pid: child.pid ?? null,
            commandLine: args.CommandLine,
            isDaemon: args.IsDaemon,
            exitCode,
            signal: exitSignal,
            durationMs: Date.now() - startedAt,
            stdout: stdout.text,
            stderr: stderr.text,
            stdoutTruncated: stdout.truncated,
            stderrTruncated: stderr.truncated,
            ...(streamErrors.length > 0 ? { streamErrors } : {}),
          },
        });
        return;
      }

      finalize({
        isError: streamErrors.length > 0,
        payload: {
          status: "running",
          backgrounded: true,
          pid: child.pid ?? null,
          commandLine: args.CommandLine,
          isDaemon: args.IsDaemon,
          durationMs: Date.now() - startedAt,
          stdout: stdout.text,
          stderr: stderr.text,
          stdoutTruncated: stdout.truncated,
          stderrTruncated: stderr.truncated,
          ...(streamErrors.length > 0 ? { streamErrors } : {}),
        },
      });
    }, args.WaitMsBeforeAsync);
  });
}

const apps = ["calculator", "notepad", "paint", "chrome", "edge"];
const appTool = {
  name: "open_app",
  description: "Open a Windows app on the user's desktop and check for a visible window.",
  inputSchema: {
    type: "object",
    properties: { app: { type: "string", enum: apps } },
    required: ["app"],
    additionalProperties: false,
  },
};

async function openApp(args) {
  if (!isPlainObject(args) || Object.keys(args).length !== 1 || !apps.includes(args.app)) {
    throw new InvalidParamsError("Expected a supported app name.");
  }
  const executable = path.join(process.env.SystemRoot, "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
  const script = fileURLToPath(new URL("./open-app.ps1", import.meta.url));
  try {
    const { stdout } = await promisify(execFile)(executable,
      ["-NoLogo", "-NoProfile", "-NonInteractive", "-File", script, "-App", args.app],
      { windowsHide: true, timeout: 20000, encoding: "utf8" });
    return { payload: JSON.parse(stdout), isError: false };
  } catch (error) {
    return { payload: { app: args.app, visible: false, error: (error.stderr || error.message).trim() }, isError: true };
  }
}

function makeErrorResponse(id, code, message) {
  return {
    jsonrpc: JSONRPC_VERSION,
    id,
    error: { code, message },
  };
}

function makeSuccessResponse(id, result) {
  return {
    jsonrpc: JSONRPC_VERSION,
    id,
    result,
  };
}

/**
 * Handles a single parsed JSON-RPC 2.0 message according to the MCP specification.
 * Returns a JSON-RPC response object, or null for notifications.
 */
export async function handleRpcMessage(message, config, options = {}) {
  if (!isPlainObject(message)) {
    return makeErrorResponse(
      null,
      JSONRPC_ERRORS.INVALID_REQUEST,
      "Invalid Request: expected a JSON object."
    );
  }

  const hasId = Object.hasOwn(message, "id");
  const id = hasId ? message.id : null;

  if (
    hasId &&
    id !== null &&
    typeof id !== "string" &&
    typeof id !== "number"
  ) {
    return makeErrorResponse(
      null,
      JSONRPC_ERRORS.INVALID_REQUEST,
      "Invalid Request: id must be a string, number, or null."
    );
  }

  if (message.jsonrpc !== JSONRPC_VERSION || typeof message.method !== "string") {
    return makeErrorResponse(
      id,
      JSONRPC_ERRORS.INVALID_REQUEST,
      "Invalid Request: jsonrpc must be '2.0' and method must be a string."
    );
  }

  const { method, params } = message;

  if (!hasId) {
    return null;
  }

  try {
    switch (method) {
      case "initialize": {
        if (params !== undefined && !isPlainObject(params)) {
          return makeErrorResponse(
            id,
            JSONRPC_ERRORS.INVALID_PARAMS,
            "Invalid params for initialize: expected an object."
          );
        }
        const requestedVersion = params?.protocolVersion;
        const protocolVersion =
          typeof requestedVersion === "string" &&
          SUPPORTED_PROTOCOL_VERSIONS.includes(requestedVersion)
            ? requestedVersion
            : LATEST_PROTOCOL_VERSION;

        return makeSuccessResponse(id, {
          protocolVersion,
          capabilities: {
            tools: {},
          },
          serverInfo: {
            name: config.serverName,
            version: SERVER_VERSION,
          },
        });
      }

      case "ping":
        return makeSuccessResponse(id, {});

      case "tools/list":
        return makeSuccessResponse(id, {
          tools: process.platform === "win32" ? [RUN_COMMAND_TOOL_DEFINITION, appTool] : [RUN_COMMAND_TOOL_DEFINITION],
        });

      case "tools/call": {
        if (!isPlainObject(params) || typeof params.name !== "string") {
          return makeErrorResponse(
            id,
            JSONRPC_ERRORS.INVALID_PARAMS,
            "Invalid params for tools/call: expected object with string 'name'."
          );
        }

        if (params.name !== TOOL_NAME && !(process.platform === "win32" && params.name === appTool.name)) {
          return makeErrorResponse(
            id,
            JSONRPC_ERRORS.INVALID_PARAMS,
            `Unknown tool: ${params.name}`
          );
        }

        let execResult;
        if (params.name === appTool.name) {
          execResult = await openApp(params.arguments);
        } else {
          const validatedArgs = validateRunCommandArgs(params.arguments);
          execResult = await executeCommand(validatedArgs, config, options);
        }

        return makeSuccessResponse(id, {
          content: [
            {
              type: "text",
              text: JSON.stringify(execResult.payload, null, 2),
            },
          ],
          isError: execResult.isError,
        });
      }

      default:
        return makeErrorResponse(
          id,
          JSONRPC_ERRORS.METHOD_NOT_FOUND,
          `Method not found: ${method}`
        );
    }
  } catch (err) {
    if (err instanceof InvalidParamsError) {
      return makeErrorResponse(id, JSONRPC_ERRORS.INVALID_PARAMS, err.message);
    }
    return makeErrorResponse(
      id,
      JSONRPC_ERRORS.INTERNAL_ERROR,
      `Internal error: ${err.message}`
    );
  }
}

export function startStdioServer(
  config,
  io = {
    input: process.stdin,
    output: process.stdout,
    error: process.stderr,
  },
  options = {}
) {
  let pendingRequests = 0;
  let inputClosed = false;

  const logError = (message) => {
    io.error.write(`[${config.serverName}] ${message}\n`);
  };

  function writeResponse(response) {
    io.output.write(`${JSON.stringify(response)}\n`);
  }

  function maybeExitOnDrain() {
    if (inputClosed && pendingRequests === 0 && typeof options.onClose === "function") {
      options.onClose();
    }
  }

  const rl = readline.createInterface({
    input: io.input,
    crlfDelay: Infinity,
  });

  rl.on("line", (rawLine) => {
    const trimmed = rawLine.trim();
    if (trimmed.length === 0) {
      return;
    }

    let parsed;
    try {
      parsed = JSON.parse(trimmed);
    } catch (err) {
      writeResponse(
        makeErrorResponse(
          null,
          JSONRPC_ERRORS.PARSE_ERROR,
          `Parse error: ${err.message}`
        )
      );
      return;
    }

    pendingRequests += 1;
    handleRpcMessage(parsed, config, { ...options, logError })
      .then((response) => {
        if (response !== null) {
          writeResponse(response);
        }
      })
      .catch((err) => {
        logError(`Unhandled error processing message: ${err.message}`);
        const id = isPlainObject(parsed) && Object.hasOwn(parsed, "id") ? parsed.id : null;
        writeResponse(
          makeErrorResponse(
            id,
            JSONRPC_ERRORS.INTERNAL_ERROR,
            `Internal error: ${err.message}`
          )
        );
      })
      .finally(() => {
        pendingRequests -= 1;
        maybeExitOnDrain();
      });
  });

  rl.on("close", () => {
    inputClosed = true;
    maybeExitOnDrain();
  });

  return rl;
}

function isMainModule() {
  if (typeof process.argv[1] !== "string" || process.argv[1].length === 0) {
    return false;
  }
  const currentFile = path.resolve(fileURLToPath(import.meta.url));
  const entryFile = path.resolve(process.argv[1]);
  if (process.platform === "win32") {
    return currentFile.toLowerCase() === entryFile.toLowerCase();
  }
  return currentFile === entryFile;
}

if (isMainModule()) {
  let config;
  try {
    config = loadConfig(process.env);
  } catch (err) {
    process.stderr.write(`Startup configuration error: ${err.message}\n`);
    process.exit(1);
  }

  startStdioServer(config, undefined, {
    onClose: () => {
      process.exit(0);
    },
  });
}
