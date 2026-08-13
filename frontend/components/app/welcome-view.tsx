import { Button } from '@/components/ui/button';

function WelcomeImage() {
  return (
    <svg
      width="64"
      height="64"
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className="mb-4 size-16 text-green-600 dark:text-green-400"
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

// What the farmer can actually ask for — shown so the first question is easy.
const EXAMPLES = [
  'गेहूं में पीले धब्बे आ रहे हैं',
  'गंभीर बीमारी आ गई है, विशेषज्ञ सहायता चाहिए',
  'दो एकड़ में कितनी खाद डालूं',
  'आज छिड़काव करूं या नहीं',
  'प्याज का मंडी भाव क्या है',
  'पीएम किसान की किस्त नहीं आई',
];

interface WelcomeViewProps {
  startButtonText: string;
  onStartCall: () => void;
}

export const WelcomeView = ({
  startButtonText,
  onStartCall,
  ref,
}: React.ComponentProps<'div'> & WelcomeViewProps) => {
  return (
    <div ref={ref}>
      <section className="bg-background flex flex-col items-center justify-center px-4 text-center">
        <WelcomeImage />

        <h1 className="text-foreground text-2xl font-semibold">फार्मी</h1>
        <p className="text-foreground max-w-prose pt-2 leading-6 font-medium">
          खेती की सलाह, अपनी भाषा में — बस बोलकर पूछिए
        </p>

        <ul className="mt-5 flex max-w-md flex-wrap items-center justify-center gap-2">
          {EXAMPLES.map((example) => (
            <li
              key={example}
              className="border-border text-muted-foreground rounded-full border px-3 py-1 text-xs"
            >
              {example}
            </li>
          ))}
        </ul>

        <div className="mt-7 flex flex-col items-center gap-3">
          <Button size="lg" onClick={onStartCall} className="w-64 rounded-full font-semibold">
            {startButtonText}
          </Button>
          <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1">
            <a
              href="/escalations"
              className="flex items-center gap-1 text-xs font-medium text-emerald-600 hover:underline dark:text-emerald-400"
            >
              📋 human escalation dashboard (Day 7) →
            </a>
            <a
              href="/analytics"
              className="flex items-center gap-1 text-xs font-medium text-emerald-600 hover:underline dark:text-emerald-400"
            >
              📊 call analytics dashboard (Day 8) →
            </a>
          </div>
        </div>

        <p className="text-muted-foreground mt-3 text-xs">माइक्रोफ़ोन की अनुमति देनी होगी</p>
      </section>

      <div className="fixed bottom-5 left-0 flex w-full items-center justify-center px-4">
        <p className="text-muted-foreground max-w-prose pt-1 text-center text-xs leading-5 font-normal text-pretty">
          फार्मी सिर्फ सलाह देती है। दवा और योजना की पक्की जानकारी के लिए अपने कृषि विज्ञान केंद्र
          या किसान कॉल सेंटर 1800-180-1551 से बात करें।
        </p>
      </div>
    </div>
  );
};
