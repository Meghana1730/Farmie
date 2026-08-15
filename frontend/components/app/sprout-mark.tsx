/** The Farmie sprout, shared by every screen so the brand stays put. */
export function SproutMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path d="M12 22V9.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      <path d="M12 15.5C12 11.9 9.1 9 5.5 9C5.5 12.6 8.4 15.5 12 15.5Z" fill="currentColor" />
      <path
        d="M12 13C12 8.9 15.4 5.5 19.5 5.5C19.5 9.6 16.1 13 12 13Z"
        fill="currentColor"
        opacity="0.7"
      />
    </svg>
  );
}
