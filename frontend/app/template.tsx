/** Re-mounts on every navigation, which replays the short fade-in defined in globals.css. */
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="page-fade">{children}</div>;
}
