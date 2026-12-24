import { useRef, useState } from 'react';
import { DISCORD_URL } from '../../config/links';
import { FiArrowRight } from 'react-icons/fi';
import { ProjectNote } from '../ProjectNote';
import { UsageNotice } from '../UsageNotice';
import githubIcon from '../../assets/github.svg';
import { formatCreatedLabel, listRecentRepos } from '../../utils/repoStorage';
import './MobileHome.css';

type Theme = 'light' | 'dark';

interface ExampleRepo {
  label: string;
  url: string;
}

const EXAMPLE_REPOS: ExampleRepo[] = [
  { label: 'RepoExplainer', url: 'https://github.com/baonguyen09/repo-explainer' },
  { label: 'FastAPI', url: 'https://github.com/fastapi/fastapi' },
  { label: 'OpenClaw', url: 'https://github.com/openclaw/openclaw' },
  { label: 'Redis', url: 'https://github.com/redis/redis' },
  { label: 'Ollama', url: 'https://github.com/ollama/ollama' },
];

// Set at build time by CI, same as the desktop Footer.
const buildSha = import.meta.env.VITE_GIT_SHA as string | undefined;
const appVersion = import.meta.env.VITE_APP_VERSION as string | undefined;

interface MobileHomeProps {
  theme: Theme;
  onToggleTheme: () => void;
  error: string | null;
  defaultQuery?: string;
  onSubmit: (query: string, instructions: string) => void;
}

const HISTORY_VISIBLE_COUNT = 4;
const HISTORY_CARDS_PER_ROW = 2;

export function MobileHome({ theme, onToggleTheme, error, defaultQuery, onSubmit }: MobileHomeProps) {
  const [showInstructions, setShowInstructions] = useState(false);
  const [examplesOpen, setExamplesOpen] = useState(true);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [history] = useState(() =>
    listRecentRepos().map((r) => ({ name: r.repo, createdLabel: formatCreatedLabel(r.updatedAt) })),
  );
  const inputRef = useRef<HTMLInputElement>(null);
  const instructionsRef = useRef<HTMLTextAreaElement>(null);
  const visibleHistory = historyExpanded ? history : history.slice(0, HISTORY_VISIBLE_COUNT);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit(inputRef.current?.value ?? '', instructionsRef.current?.value ?? '');
  };

  const pickExample = (url: string) => {
    if (inputRef.current) {
      inputRef.current.value = url;
      inputRef.current.focus();
    }
  };

  return (
    <div className="mh-screen">
      <div className="mh-header">
        <div className="mh-header-row">
          <a href="/" className="mh-logo-link">
            <img src="/logo.png" alt="" className="mh-logo-img" />
            <span className="mh-logo-text">
              <span className="mh-logo-repo">Repo</span>
              <span className="mh-logo-explainer">Explainer</span>
            </span>
          </a>
          <div className="mh-header-actions">
            <button
              type="button"
              className="mh-icon-btn"
              onClick={onToggleTheme}
              aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
              title={theme === 'light' ? 'Dark mode' : 'Light mode'}
            >
              {theme === 'light' ? '🌙' : '☀️'}
            </button>
            <a
              href="https://github.com/BaoNguyen09/repo-explainer"
              target="_blank"
              rel="noopener noreferrer"
              className="mh-icon-btn"
              title="View source on GitHub"
            >
              <img src={githubIcon} alt="GitHub" className="mh-github-icon" />
            </a>
          </div>
        </div>
        <div className="mh-header-divider" />
      </div>

      <div className="mh-body">
        <h1 className="mh-title">
          Understand
          <br />
          any repository
        </h1>
        <p className="mh-subtitle">
          Get AI explanations of any GitHub repository.
        </p>

        <form onSubmit={handleSubmit}>
          <div className="mh-input-row">
            <input
              ref={inputRef}
              defaultValue={defaultQuery}
              placeholder="github.com/username/repo"
              className="mh-input"
              autoComplete="off"
            />
            <button type="submit" className="mh-submit-btn" aria-label="Explain repository">
              <FiArrowRight />
            </button>
          </div>

          {showInstructions && (
            <textarea
              ref={instructionsRef}
              rows={2}
              placeholder="e.g. Focus on API design, explain the auth flow…"
              className="mh-instructions"
            />
          )}
          <button
            type="button"
            className="mh-instructions-toggle"
            onClick={() => setShowInstructions((v) => !v)}
          >
            {showInstructions ? '− Hide instructions' : '+ Ask something specific'}
          </button>
        </form>

        {!error && <UsageNotice />}
        {error && (
          <p className="mh-error">
            {error}{' · '}
            <a href={DISCORD_URL} target="_blank" rel="noopener noreferrer">
              Tell me on Discord
            </a>
          </p>
        )}

        <div className="mh-examples">
          <button
            type="button"
            className="mh-examples-toggle"
            onClick={() => setExamplesOpen((v) => !v)}
          >
            <span className="mh-examples-label">Try an example</span>
            <span className="mh-examples-chevron">{examplesOpen ? '▴' : '▾'}</span>
          </button>
          {examplesOpen && (
            <div className="mh-examples-chips">
              {EXAMPLE_REPOS.map((ex) => (
                <button
                  key={ex.label}
                  type="button"
                  className="mh-chip"
                  onClick={() => pickExample(ex.url)}
                >
                  {ex.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {history.length > 0 && (
          <div className="mh-history">
            <div className="mh-history-header">
              <span className="mh-history-label">Recent repos</span>
              {history.length > HISTORY_VISIBLE_COUNT && (
                <button
                  type="button"
                  className="mh-history-toggle"
                  onClick={() => setHistoryExpanded((v) => !v)}
                >
                  {historyExpanded ? 'Show less' : `See all (${history.length})`}
                </button>
              )}
            </div>
            <div
              className={[
                'mh-history-grid',
                historyExpanded ? 'mh-history-grid-expanded' : '',
                visibleHistory.length > HISTORY_CARDS_PER_ROW ? 'mh-history-grid-left' : 'mh-history-grid-center',
              ].filter(Boolean).join(' ')}
            >
              {visibleHistory.map((h) => (
                <button
                  key={h.name}
                  type="button"
                  className="mh-history-card"
                  onClick={() => onSubmit(`https://github.com/${h.name}`, '')}
                >
                  <span className="mh-history-name">{h.name}</span>
                  <span className="mh-history-created">{h.createdLabel}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <ProjectNote />
      </div>

      <div className="mh-footer">
        <div className="mh-footer-divider" />
        <div className="mh-footer-content">
          <p>
            Feedback?{' '}
            <a href={DISCORD_URL} target="_blank" rel="noopener noreferrer">
              Join the Discord
            </a>
          </p>
          <p>
            Made by{' '}
            <a
              href="https://thienbao.dev?referrer=repo-explainer&utm_source=repo-explainer&utm_medium=footer&utm_campaign=referral"
              target="_blank"
              rel="noopener noreferrer"
            >
              thienbao.dev
            </a>
          </p>
          {(appVersion || buildSha) && (
            <p className="mh-footer-build" title={buildSha ? `Build ${buildSha.slice(0, 7)}` : undefined}>
              {appVersion ? `v${appVersion}` : `Build: ${buildSha!.slice(0, 7)}`}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
