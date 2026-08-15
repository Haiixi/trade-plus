import { python } from '@codemirror/lang-python';
import CodeMirror from '@uiw/react-codemirror';

type StrategyEditorProps = {
  value: string;
  onChange?: (value: string) => void;
  readOnly?: boolean;
  height?: string;
};

export function StrategyEditor({
  value,
  onChange,
  readOnly = false,
  height = 'min(420px, 55dvh)',
}: StrategyEditorProps) {
  return (
    <div className="strategy-editor-wrap">
      <CodeMirror
        value={value}
        height={height}
        extensions={[python()]}
        editable={!readOnly}
        readOnly={readOnly}
        basicSetup={{
          lineNumbers: true,
          foldGutter: true,
          highlightActiveLine: !readOnly,
        }}
        onChange={onChange}
        theme="light"
        style={{
          fontSize: 13,
          border: '1px solid var(--border)',
          borderRadius: 'var(--radius-sm)',
          overflow: 'hidden',
          background: 'var(--surface)',
        }}
      />
    </div>
  );
}
