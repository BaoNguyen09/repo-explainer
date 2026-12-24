import { DISCORD_URL, GITHUB_SPONSORS_URL } from '../../config/links';
import './ProjectNote.css';

/** Says who pays for the site, and how to get help when it breaks. */
export function ProjectNote() {
  return (
    <p className="project-note">
      This is a personal project that I pay for myself. If it runs out of credit or something breaks,{' '}
      <a href={DISCORD_URL} target="_blank" rel="noopener noreferrer">
        tell me on Discord
      </a>{' '}
      and I&apos;ll fix it.
      {GITHUB_SPONSORS_URL && (
        <>
          {' '}
          If it helps you, please consider{' '}
          <a href={GITHUB_SPONSORS_URL} target="_blank" rel="noopener noreferrer">
            sponsoring it on GitHub
          </a>
          .
        </>
      )}
    </p>
  );
}
