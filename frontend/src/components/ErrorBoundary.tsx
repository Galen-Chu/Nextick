import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * 主要內容區的錯誤邊界：攔截分頁渲染錯誤與 React.lazy chunk 載入失敗
 * （部署新版後舊分頁的 chunk 已不存在是常態），提供「重新載入」還原。
 * 標頭與頁籤不包在內——壞掉的只有內容區，導覽仍可用。
 */
export default class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('ErrorBoundary', error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      const chunkFailed = /Loading chunk|dynamically imported module|Failed to fetch/i
        .test(this.state.error.message);
      return (
        <div className="banner warn" role="alert">
          {chunkFailed ? '頁面模組載入失敗（可能剛部署新版）。' : '這個分頁顯示時發生錯誤。'}
          <button className="ghost" style={{ marginLeft: 12 }}
            onClick={() => window.location.reload()}>重新載入</button>
          <details style={{ marginTop: 6 }}>
            <summary className="dim">錯誤訊息</summary>
            <pre className="dim" style={{ whiteSpace: 'pre-wrap' }}>{this.state.error.message}</pre>
          </details>
        </div>
      );
    }
    return this.props.children;
  }
}
