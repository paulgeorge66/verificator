import { useCallback, useRef } from "react";
import Editor, { DiffEditor, type OnMount } from "@monaco-editor/react";
import type { editor } from "monaco-editor";
import type { EditorViewMode } from "../../lib/types";

interface MonacoEditorPaneProps {
  value: string;
  onChange: (value: string) => void;
  mode?: EditorViewMode;
  originalValue?: string;
  previewValue?: string;
}

export function MonacoEditorPane({
  value,
  onChange,
  mode = "edit",
  originalValue,
  previewValue,
}: MonacoEditorPaneProps) {
  const editorRef = useRef<editor.IStandaloneCodeEditor | null>(null);
  const themeRegisteredRef = useRef(false);

  const onMount: OnMount = useCallback((instance, monaco) => {
    editorRef.current = instance;
    if (!themeRegisteredRef.current) {
      monaco.editor.defineTheme("verificator-day", {
        base: "vs",
        inherit: true,
        rules: [
          { token: "keyword", foreground: "0F6CBD", fontStyle: "bold" },
          { token: "number", foreground: "C2410C" },
          { token: "string", foreground: "15803D" },
          { token: "comment", foreground: "7C8EA3", fontStyle: "italic" },
          { token: "identifier", foreground: "213547" },
        ],
        colors: {
          "editor.background": "#F4F9FD",
          "editor.foreground": "#213547",
          "editorLineNumber.foreground": "#93A8BC",
          "editorLineNumber.activeForeground": "#45637D",
          "editorCursor.foreground": "#0EA5E9",
          "editor.selectionBackground": "#CDEEFF",
          "editor.inactiveSelectionBackground": "#E3F4FD",
          "editor.lineHighlightBackground": "#EAF5FB",
          "editorGutter.background": "#EEF7FC",
          "editorIndentGuide.background1": "#D7E6F1",
          "editorIndentGuide.activeBackground1": "#AFC8D8",
          "editorBracketMatch.background": "#DFF4FF",
          "editorBracketMatch.border": "#7DD3FC",
          "diffEditor.insertedTextBackground": "#D8F5E4",
          "diffEditor.removedTextBackground": "#FDE2E8",
          "diffEditor.insertedLineBackground": "#ECFDF3",
          "diffEditor.removedLineBackground": "#FFF1F4",
        },
      });
      themeRegisteredRef.current = true;
    }
    if (!monaco.languages.getLanguages().some((lang: { id: string }) => lang.id === "verilog")) {
      monaco.languages.register({ id: "verilog" });
      monaco.languages.setMonarchTokensProvider("verilog", {
        keywords: [
          "module",
          "endmodule",
          "input",
          "output",
          "inout",
          "wire",
          "reg",
          "logic",
          "always",
          "always_ff",
          "always_comb",
          "begin",
          "end",
          "if",
          "else",
          "case",
          "default",
        ],
        tokenizer: {
          root: [
            [/[a-zA-Z_]\w*/, { cases: { "@keywords": "keyword", "@default": "identifier" } }],
            [/\d+'[bBoOdDhH][0-9a-fA-FxXzZ_]+/, "number"],
            [/\d+/, "number"],
            [/\/\/.*$/, "comment"],
            [/\/\*/, "comment", "@comment"],
            [/"/, "string", "@string"],
          ],
          comment: [
            [/[^\/*]+/, "comment"],
            [/\/\*/, "comment", "@push"],
            [/\*\//, "comment", "@pop"],
            [/[\/*]/, "comment"],
          ],
          string: [
            [/[^\\"]+/, "string"],
            [/\\./, "string.escape"],
            [/"/, "string", "@pop"],
          ],
        },
      });
    }
  }, []);

  return (
    <div className="h-full overflow-hidden rounded-[28px] border border-white/85 bg-[linear-gradient(180deg,#f8fbff_0%,#eef5fb_100%)] p-2 shadow-[0_28px_70px_rgba(148,163,184,0.22)]">
      <div className="h-full overflow-hidden rounded-[22px] border border-sky-200/90 bg-[linear-gradient(180deg,#f7fbfe_0%,#edf6fb_100%)] shadow-[inset_0_1px_0_rgba(255,255,255,0.92),0_1px_0_rgba(191,219,254,0.5)]">
      {mode === "diff" && originalValue !== undefined && previewValue !== undefined ? (
        <DiffEditor
          height="100%"
          language="verilog"
          original={originalValue}
          modified={previewValue}
          theme="verificator-day"
          options={{
            minimap: { enabled: false },
            fontSize: 14,
            renderSideBySide: true,
            readOnly: true,
            automaticLayout: true,
            fontFamily: "'JetBrains Mono', Consolas, monospace",
          }}
        />
      ) : (
        <Editor
          height="100%"
          language="verilog"
          value={mode === "preview" && previewValue !== undefined ? previewValue : value}
          onChange={(next) => onChange(next ?? "")}
          onMount={onMount}
          theme="verificator-day"
          options={{
            minimap: { enabled: false },
            fontSize: 14,
            lineNumbers: "on",
            automaticLayout: true,
            smoothScrolling: true,
            fontFamily: "'JetBrains Mono', Consolas, monospace",
            scrollBeyondLastLine: false,
            readOnly: mode === "preview",
          }}
        />
      )}
      </div>
    </div>
  );
}
