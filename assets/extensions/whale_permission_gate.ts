/**
 * Whale Maid Pet Permission Gate Extension for Pi RPC Mode.
 * Prompts for user confirmation via ctx.ui.confirm before executing
 * non-read-only tools (bash, edit, write, or mutating MCP/custom tools).
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const READ_ONLY_TOOLS = new Set(["read", "grep", "find", "ls"]);

function formatToolPreview(toolName: string, input: Record<string, unknown> | undefined): string {
	if (!input) return "(无参数)";
	if (toolName === "bash" && typeof input.command === "string") {
		return `命令：\n${input.command.slice(0, 600)}`;
	}
	if ((toolName === "write" || toolName === "edit") && typeof input.path === "string") {
		const extra =
			typeof input.content === "string"
				? `\n内容预览：\n${input.content.slice(0, 320)}${input.content.length > 320 ? "\n..." : ""}`
				: "";
		return `文件：${input.path}${extra}`;
	}
	try {
		const raw = JSON.stringify(input, null, 2);
		return raw.length > 600 ? `${raw.slice(0, 600)}\n...` : raw;
	} catch {
		return String(input);
	}
}

export default function (pi: ExtensionAPI) {
	pi.on("tool_call", async (event, ctx) => {
		if (READ_ONLY_TOOLS.has(event.toolName)) {
			return undefined;
		}
		if (!ctx.hasUI) {
			return { block: true, reason: "当前无确认界面，已拦截修改或执行类操作" };
		}

		const preview = formatToolPreview(event.toolName, event.input as Record<string, unknown> | undefined);
		const confirmed = await ctx.ui.confirm(
			`小鲸女仆请求执行工具：${event.toolName}`,
			`${preview}\n\n是否允许执行该操作？`,
		);

		if (!confirmed) {
			return { block: true, reason: "用户拒绝了本次操作" };
		}
		return undefined;
	});
}
