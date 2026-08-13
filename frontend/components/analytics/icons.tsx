/**
 * The handful of glyphs the dashboard needs, drawn inline.
 *
 * Hand-drawn rather than pulled from an icon package because every one of these
 * sits beside a status colour, where the icon is the accessibility channel —
 * a red number and a green number must still be tellable apart with the colour
 * removed. Six paths is not worth an import.
 */

type IconProps = React.ComponentProps<'svg'>;

function Icon({ children, ...props }: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      {...props}
    >
      {children}
    </svg>
  );
}

export const PhoneIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M6.5 3h-2A1.5 1.5 0 0 0 3 4.6c.3 3.6 1.9 7 4.4 9.6 2.5 2.5 5.9 4.1 9.5 4.4a1.5 1.5 0 0 0 1.6-1.5v-2a1.5 1.5 0 0 0-1.3-1.5l-1.9-.3a1.5 1.5 0 0 0-1.5.7l-.6 1a12 12 0 0 1-5-5l1-.6a1.5 1.5 0 0 0 .7-1.5l-.3-1.9A1.5 1.5 0 0 0 6.5 3Z" />
  </Icon>
);

export const CheckIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="9" />
    <path d="m8.5 12 2.5 2.5 4.5-5" />
  </Icon>
);

export const CrossIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="9" />
    <path d="m9.5 9.5 5 5m0-5-5 5" />
  </Icon>
);

export const TargetIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.5" />
    <circle cx="12" cy="12" r="4.5" />
    <circle cx="12" cy="12" r="1" fill="currentColor" />
  </Icon>
);

export const BrowserIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="3" y="4.5" width="18" height="15" rx="2.5" />
    <path d="M3 9h18M6.5 6.8h.01M9 6.8h.01" />
  </Icon>
);

export const BoltIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M13 2.5 4.5 13.2h6L11 21.5 19.5 10.8h-6L13 2.5Z" />
  </Icon>
);

export const ShieldIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 21.5s7.5-3.4 7.5-9V5.6L12 2.5 4.5 5.6v6.9c0 5.6 7.5 9 7.5 9Z" />
    <path d="m9 11.8 2.2 2.2L15.2 10" />
  </Icon>
);

export const ArrowLeftIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M19 12H5m0 0 6-6m-6 6 6 6" />
  </Icon>
);

export const RefreshIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1" />
    <path d="M20.7 4.6v4.9h-4.9" />
  </Icon>
);

export const LeafIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 22V9.5" />
    <path d="M12 15.5C12 11.9 9.1 9 5.5 9c0 3.6 2.9 6.5 6.5 6.5Z" fill="currentColor" />
    <path
      d="M12 13c0-4.1 3.4-7.5 7.5-7.5 0 4.1-3.4 7.5-7.5 7.5Z"
      fill="currentColor"
      opacity="0.65"
    />
  </Icon>
);
