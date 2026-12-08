// agentbar-opencode-plugin: installed by `agentbar install`; `agentbar uninstall` removes it.
//
// OpenCode's counterpart of `agentbar-hook`. It listens to the OpenCode server's event
// stream and forwards the events agentbar needs to the agentbar daemon's Unix socket,
// one JSON line per connection, in the same envelope the hook forwarder sends. The
// adapter in the daemon (src/agentbar/adapters/opencode.py) maps them to tile states.
//
// Like the hook forwarder it never throws and never blocks OpenCode: a missing daemon
// just means the message is dropped. It needs no dependencies, so it can live as a
// single file in ~/.config/opencode/plugins/.
//
// Titles: OpenCode auto-titles every session. The plugin's `title` hook runs as each
// auto-title starts and tells the daemon (session.title.generating), so the daemon can
// tell the rename that follows from one you make yourself; only yours labels the tile.
//
// Subagents are child sessions in OpenCode. The plugin resolves each session's root
// (the session with no parent) and sends events from below it with `agent_id` set to
// the child directly under the root, so the daemon draws them as that child's square.

import { createConnection } from "node:net"
import { homedir } from "node:os"
import { join } from "node:path"

const EVENT_TYPES = [
  "session.created",
  "session.deleted",
  "session.archived",
  "session.renamed",
  "session.moved",
  "session.execution.started",
  "session.execution.succeeded",
  "session.execution.failed",
  "session.execution.interrupted",
  "session.tool.input.started",
  "session.tool.called",
  "session.step.ended",
  "session.step.failed",
  "session.compaction.ended",
  "session.compaction.failed",
  "permission.asked",
  "permission.replied",
  "form.created",
  "form.replied",
  "form.cancelled",
] as const

// Events whose token counts feed the built-in `tokens` plugin.
const USAGE_TYPES = new Set([
  "session.step.ended",
  "session.step.failed",
  "session.compaction.ended",
  "session.compaction.failed",
])

const CONNECT_TIMEOUT_MS = 250
const MAX_DEPTH = 8 // parent links followed when looking for a session's root
const MAX_CACHED = 2000

type Info = { parentID?: string; cwd?: string; agent?: string }
type Message = Record<string, unknown>

function socketPath(): string {
  if (process.env.AGENTBAR_SOCKET) return process.env.AGENTBAR_SOCKET
  const base = process.env.XDG_STATE_HOME || join(homedir(), ".local", "state")
  return join(base, "agentbar", "agentbar.sock")
}

function send(message: Message): Promise<void> {
  return new Promise((resolve) => {
    try {
      const sock = createConnection(socketPath())
      const done = () => {
        sock.destroy()
        resolve()
      }
      sock.setTimeout(CONNECT_TIMEOUT_MS, done)
      sock.on("error", done)
      sock.on("connect", () => sock.end(JSON.stringify(message) + "\n", done))
    } catch {
      resolve()
    }
  })
}

function cwdOf(location: unknown, subpath: unknown): string | undefined {
  const directory = (location as { directory?: unknown } | undefined)?.directory
  if (typeof directory !== "string") return undefined
  return typeof subpath === "string" && subpath ? join(directory, subpath) : directory
}

type Kinds = { input: number; output: number; reasoning: number; cache_read: number; cache_write: number }

// A step's tokens by kind (OpenCode's TokenUsage.Info), for the dropdown's breakdown.
function tokenKinds(tokens: unknown): Kinds {
  const t = tokens as { input?: number; output?: number; reasoning?: number; cache?: { read?: number; write?: number } }
  const n = (v: unknown) => (typeof v === "number" && Number.isFinite(v) && v > 0 ? v : 0)
  if (!t || typeof t !== "object") return { input: 0, output: 0, reasoning: 0, cache_read: 0, cache_write: 0 }
  return {
    input: n(t.input),
    output: n(t.output),
    reasoning: n(t.reasoning),
    cache_read: n(t.cache?.read),
    cache_write: n(t.cache?.write),
  }
}

function sessionOf(type: string, data: Record<string, any>): string | undefined {
  if (type === "form.created") return data.form?.sessionID
  return typeof data.sessionID === "string" ? data.sessionID : undefined
}

export default {
  id: "agentbar",
  setup(ctx: any) {
    const sessions = new Map<string, Info>()
    const toolNames = new Map<string, string>() // tool call id -> tool name
    let queue: Promise<void> = Promise.resolve() // keeps messages in event order

    const remember = <V>(map: Map<string, V>, key: string, value: V) => {
      if (map.size >= MAX_CACHED) map.delete(map.keys().next().value as string)
      map.set(key, value)
    }

    const lookup = async (sessionID: string): Promise<Info> => {
      const known = sessions.get(sessionID)
      if (known) return known
      try {
        const s = await ctx.session.get({ sessionID })
        const info = { parentID: s?.parentID, cwd: cwdOf(s?.location, s?.subpath), agent: s?.agent }
        remember(sessions, sessionID, info)
        return info
      } catch {
        return {}
      }
    }

    // The root session, and the child directly under it when the event comes from a subagent.
    const resolve = async (sessionID: string) => {
      const chain = [sessionID]
      let info = await lookup(sessionID)
      const own = info
      while (info.parentID && chain.length < MAX_DEPTH) {
        chain.push(info.parentID)
        info = await lookup(info.parentID)
      }
      const root = chain[chain.length - 1]
      const agentID = chain.length > 1 ? chain[chain.length - 2] : undefined
      const agent = agentID ? await lookup(agentID) : undefined
      return { root, agentID, agentType: agent?.agent, cwd: info.cwd ?? own.cwd }
    }

    const handle = async (event: any) => {
      const type: string = event?.type
      const data: Record<string, any> = event?.data ?? {}
      const sessionID = sessionOf(type, data)
      if (!type || !sessionID) return
      if (type === "session.created") {
        remember(sessions, sessionID, {
          parentID: data.parentID,
          cwd: cwdOf(data.location, data.subpath) ?? cwdOf(event.location, undefined),
          agent: data.agent,
        })
      }
      if (type === "session.moved") {
        // Its folder changed: the cached one would otherwise label it (and pick its icon)
        // for as long as this plugin runs. Without a usable location, forget the entry so
        // the next lookup asks OpenCode.
        const known = sessions.get(sessionID)
        const cwd = cwdOf(data.location, data.subpath)
        if (known && cwd) remember(sessions, sessionID, { ...known, cwd })
        else sessions.delete(sessionID)
      }
      if (type === "session.tool.input.started" && typeof data.id === "string") {
        remember(toolNames, data.id, data.name)
        return // session.tool.called follows once the call is ready to run
      }
      const ts = typeof event.created === "number" ? event.created / 1000 : Date.now() / 1000
      const eventID = typeof event.id === "string" ? event.id : undefined
      if (USAGE_TYPES.has(type)) {
        const kinds = tokenKinds(data.tokens)
        const tokens = kinds.input + kinds.output + kinds.reasoning + kinds.cache_read + kinds.cache_write
        const usage = { v: 1, type: "usage", source: "opencode", ts, event_id: eventID, tokens, kinds }
        if (tokens > 0) queue = queue.then(() => send(usage))
        if (type.startsWith("session.compaction.")) return
      }
      const where = await resolve(sessionID)
      const payload: Message = {
        event: type,
        session_id: where.root,
        origin_id: sessionID,
        agent_id: where.agentID ?? null,
        agent_type: where.agentType ?? null,
        cwd: where.cwd ?? cwdOf(event.location, undefined) ?? null,
        tool: type === "session.tool.called" ? (toolNames.get(data.id) ?? null) : null,
        action: type === "permission.asked" ? (data.action ?? null) : null,
        reason: type === "session.execution.interrupted" ? (data.reason ?? null) : null,
        title: type === "session.renamed" && typeof data.title === "string" ? data.title : null,
      }
      if (type === "session.deleted" || type === "session.archived") sessions.delete(sessionID)
      queue = queue.then(() => send({ v: 1, type: "event", source: "opencode", ts, event_id: eventID, pid: null, payload }))
    }

    // OpenCode is about to auto-title a session. Returns at once: the hook must never hold
    // up title generation. A subagent's title is no use (its square has no label).
    const onTitle = (event: any) => {
      const sessionID = event?.sessionID
      if (typeof sessionID !== "string") return
      void (async () => {
        try {
          const where = await resolve(sessionID)
          if (where.agentID) return
          const payload: Message = {
            event: "session.title.generating",
            session_id: where.root,
            origin_id: sessionID,
            agent_id: null,
            agent_type: null,
            cwd: where.cwd ?? null,
          }
          queue = queue.then(() => send({ v: 1, type: "event", source: "opencode", ts: Date.now() / 1000, pid: null, payload }))
        } catch {
          // a missed mark only means OpenCode's own title may label the tile
        }
      })()
    }
    let titleHook: { dispose(): Promise<void> } | undefined
    let unloaded = false
    void (async () => {
      try {
        const registration = await ctx.session.hook("title", onTitle)
        if (unloaded) void registration.dispose().catch(() => {})
        else titleHook = registration
      } catch {
        // no title hook: auto-titles count as renames, so they'd label tiles
      }
    })()

    const controller = new AbortController()
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({ types: [...EVENT_TYPES], signal: controller.signal })) {
          try {
            await handle(event)
          } catch {
            // never let one odd event stop the forwarder
          }
        }
      } catch {
        // aborted on unload, or the stream failed; agentbar must never break OpenCode
      }
    })()
    return () => {
      unloaded = true
      controller.abort()
      void titleHook?.dispose().catch(() => {})
    }
  },
}
