import { CheckCircle2, GitPullRequest, ShieldCheck } from 'lucide-react'
import styles from './App.module.css'

export function App() {
  return (
    <div className={styles.page}>
      <header className={styles.topbar}>
        <div className={styles.topbarInner}>
          <div className={styles.brand}>
            <GitPullRequest size={20} aria-hidden="true" />
            <span>Code Review Agent</span>
          </div>
          <span className={styles.badge}>MVP Workspace</span>
        </div>
      </header>

      <main className={styles.main}>
        <section className={styles.box} aria-labelledby="setup-heading">
          <div className={styles.boxHeader}>
            <h1 id="setup-heading" className={styles.boxTitle}>
              <ShieldCheck size={16} aria-hidden="true" />
              Frontend Starter Ready
            </h1>
            <span className={styles.statusPill}>
              <CheckCircle2 size={14} aria-hidden="true" />
              Ready
            </span>
          </div>

          <div className={styles.boxBody}>
            <p className={styles.description}>
              React JSX workspace styled with GitHub-inspired CSS tokens and CSS Modules.
              Authentication, repositories, pull requests, and review findings will connect here next.
            </p>
            <div className={styles.metaRow}>
              <span className={styles.metaItem}>React + Vite</span>
              <span className={styles.metaItem}>TanStack Query</span>
              <span className={styles.metaItem}>React Router</span>
              <span className={styles.metaItem}>Zod Validation</span>
            </div>
          </div>
        </section>
      </main>
    </div>
  )
}

export default App
