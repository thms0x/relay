import { Download, FileText } from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { CopyButton } from './ui'

export function Report({
  analysis,
  runId,
  previous,
}: {
  analysis: string
  runId: string
  previous: boolean
}) {
  function download() {
    const url = URL.createObjectURL(new Blob([analysis], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `sentinelops-${runId}.md`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return (
    <section className="report-panel" aria-labelledby="report-title">
      <div className="report-heading">
        <h2 id="report-title">
          <FileText size={18} />
          {previous ? 'Previous report' : 'Investigation report'}
        </h2>
        <div className="flex items-center gap-1">
          <CopyButton text={analysis} label="Copy report" />
          <button className="button button-quiet" onClick={download}>
            <Download size={14} />
            <span>Download</span>
          </button>
        </div>
      </div>
      <div className="markdown">
        <Markdown
          remarkPlugins={[remarkGfm]}
          skipHtml
          components={{
            // No remote images or raw HTML: reports can contain untrusted alert content.
            img: ({ alt }) => <span className="muted">[Image omitted{alt ? `: ${alt}` : ''}]</span>,
            a: ({ href, children }) => (
              <a href={href} target="_blank" rel="noreferrer noopener">
                {children}
              </a>
            ),
            table: ({ children }) => (
              <div className="table-scroll" tabIndex={0} role="region" aria-label="Report table">
                <table>{children}</table>
              </div>
            ),
            pre: ({ children }) => <pre tabIndex={0}>{children}</pre>,
          }}
        >
          {analysis || 'The investigator returned an empty report.'}
        </Markdown>
      </div>
      <div className="report-footnote">
        AI-generated analysis · Review findings against the cited evidence. Reports and evidence are
        saved to this investigation.
      </div>
    </section>
  )
}
