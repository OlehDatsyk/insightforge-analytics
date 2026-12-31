import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lightbulb, SendHorizontal, ShieldCheck, Sparkles, TriangleAlert, Trash2 } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { api } from "~/api/client";
import type { AiSettings, Answer, Conversation, ConversationRef } from "~/api/types";
import { timeAgo } from "~/lib/format";
import { useTitle } from "~/lib/hooks";
import { useWorkspace } from "~/lib/session";
import { DatasetSelect, useReadyDatasets } from "~/spec/pickers";
import { Button, Empty, Failure, IconButton, LinkButton, Loading, Note, PageHeader } from "~/ui/basics";
import { Checkbox, TextArea } from "~/ui/forms";
import { Confirm } from "~/ui/overlays";
import { ResultView, TextList } from "~/ui/ResultView";

const PROVIDERS: Record<string, string> = { anthropic: "Anthropic", openai: "OpenAI", gemini: "Google Gemini" };

export function Assistant() {
  const ws = useWorkspace();
  const { conversationId } = useParams();
  const [params] = useSearchParams();
  useTitle("Assistant");
  const datasets = useReadyDatasets();
  const list = useQuery({ queryKey: [ws.id, "conversations"], queryFn: ({ signal }) => api.get<ConversationRef[]>(ws.api("/assistant/conversations"), signal) });
  const conversation = useQuery({
    queryKey: [ws.id, "conversation", conversationId],
    enabled: !!conversationId,
    queryFn: ({ signal }) => api.get<Conversation>(ws.api(`/assistant/conversations/${conversationId}`), signal),
  });
  if (datasets.isPending || (conversationId && conversation.isPending)) return <Loading />;
  const failed = datasets.error ?? conversation.error;
  if (failed) return <Failure error={failed} />;
  if (!datasets.data?.length && !conversation.data)
    return (
      <>
        <PageHeader title="Assistant" />
        <Empty title="There is no dataset to ask about yet" action={<LinkButton look="primary" to={ws.to("/datasets")}>Go to datasets</LinkButton>}>
          Add a file first, then ask questions about it in plain English.
        </Empty>
      </>
    );
  const first = conversation.data?.dataset_id ?? params.get("dataset") ?? datasets.data?.[0]?.id ?? "";
  return (
    <>
      <PageHeader title="Assistant">Ask about your data in plain English. The numbers come from the calculation engine, never from a language model.</PageHeader>
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_17rem]">
        <Thread key={conversationId ?? "new"} conversation={conversation.data} firstDataset={first} />
        <Conversations list={list.data ?? []} current={conversationId} />
      </div>
    </>
  );
}

function Thread({ conversation, firstDataset }: { conversation?: Conversation; firstDataset: string }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [datasetId, setDatasetId] = useState(firstDataset);
  const [question, setQuestion] = useState("");
  const [useAi, setUseAi] = useState(true);
  const end = useRef<HTMLDivElement>(null);
  const ai = useQuery({ queryKey: [ws.id, "ai"], queryFn: ({ signal }) => api.get<AiSettings>(ws.api("/ai"), signal) });
  const ask = useMutation({
    mutationFn: (text: string) =>
      api.post<Conversation>(ws.api("/assistant/ask"), { dataset_id: datasetId, question: text, conversation_id: conversation?.id ?? null, use_ai: useAi }),
    onSuccess: (updated) => {
      setQuestion("");
      client.setQueryData([ws.id, "conversation", updated.id], updated);
      void client.invalidateQueries({ queryKey: [ws.id, "conversations"] });
      void client.invalidateQueries({ queryKey: [ws.id, "analyses"] });
      if (!conversation) navigate(ws.to(`/assistant/${updated.id}`));
    },
  });
  const messages = conversation?.messages ?? [];
  const count = messages.length;
  useEffect(() => {
    // The newest question goes to the top of the window, with its answer below.
    if (count) end.current?.querySelector("article:last-of-type")?.scrollIntoView({ block: "start" });
  }, [count]);
  const suggestions = useQuery({
    queryKey: [ws.id, "suggestions", datasetId],
    enabled: !!datasetId,
    queryFn: ({ signal }) => api.get<string[]>(ws.api(`/assistant/suggestions/${datasetId}`), signal),
  });
  const send = (text: string) => {
    if (text.trim().length >= 3 && datasetId && !ask.isPending) ask.mutate(text.trim());
  };
  return (
    <div className="min-w-0 space-y-5" ref={end}>
      {messages.map((message) =>
        message.role === "user" ? (
          <article key={message.id} className="scroll-mt-4" aria-label="Your question">
            <p className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-sm bg-brand px-4 py-2.5 text-white">{message.text}</p>
          </article>
        ) : (
          <section key={message.id} aria-label="Answer" className="card p-4 sm:p-5">
            {message.answer ? <AnswerView answer={message.answer} /> : <p>{message.text}</p>}
          </section>
        ),
      )}
      {ask.isPending && (
        <>
          <p className="ml-auto w-fit max-w-[85%] rounded-xl rounded-br-sm bg-brand px-4 py-2.5 text-white">{ask.variables}</p>
          <Loading text="Calculating the answer…" />
        </>
      )}
      <form
        className="card space-y-3 p-4"
        aria-label="Ask a question"
        onSubmit={(event) => {
          event.preventDefault();
          send(question);
        }}
      >
        {ask.isError && <Failure error={ask.error} />}
        <div className="max-w-md">
          <DatasetSelect label="Ask about" value={datasetId} onChange={setDatasetId} disabled={!!conversation} />
        </div>
        <TextArea
          label="Question"
          rows={2}
          maxLength={1000}
          value={question}
          placeholder="For example: Which region had the highest revenue in 2025?"
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              send(question);
            }
          }}
        />
        <div className="flex flex-wrap items-center justify-between gap-3">
          {ai.data?.configured ? (
            <Checkbox label={`Use ${PROVIDERS[ai.data.provider ?? ""] ?? "AI"} (${ai.data.model})`} hint={ai.data.share_results ? "Column names, frequent category values and calculated results are sent to the provider, but no rows." : "Only column names are sent to the provider."} checked={useAi} onChange={(e) => setUseAi(e.target.checked)} />
          ) : (
            <p className="max-w-[60ch] text-[0.88rem] text-muted">
              The built-in analyst answers common questions without any AI provider.
              {ws.can("admin") && (
                <>
                  {" "}
                  <Link className="link" to={ws.to("/settings#ai")}>
                    Connect a provider
                  </Link>{" "}
                  for freer questions.
                </>
              )}
            </p>
          )}
          <Button type="submit" look="primary" icon={SendHorizontal} busy={ask.isPending} disabled={question.trim().length < 3 || !datasetId}>
            Ask
          </Button>
        </div>
        {!!suggestions.data?.length && !ask.isPending && (
          <div>
            <p className="mb-1.5 text-[0.88rem] text-muted">Questions that fit this dataset</p>
            <ul className="flex flex-wrap gap-2">
              {suggestions.data.map((text) => (
                <li key={text}>
                  <Button small onClick={() => send(text)} className="!whitespace-normal text-left">
                    {text}
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </form>
    </div>
  );
}

function Part({ icon, title, hint, children }: { icon: ReactNode; title: string; hint: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-4">
      <h3 className="flex items-center gap-2">
        {icon} {title}
      </h3>
      <p className="mb-2 text-[0.88rem] text-muted">{hint}</p>
      {children}
    </section>
  );
}

function AnswerView({ answer }: { answer: Answer }) {
  const model = answer.source.provider ? `${PROVIDERS[answer.source.provider] ?? answer.source.provider} (${answer.source.model})` : "";
  return (
    <div className="space-y-4">
      {answer.notice && <Note tone="warn">{answer.notice}</Note>}
      {answer.understood && <p className="text-muted">Understood as: {answer.understood}</p>}
      <p className="max-w-[75ch] text-[1.06rem]">{answer.summary}</p>
      {!!answer.results.length && (
        <Part icon={<ShieldCheck size={18} className="text-good" aria-hidden />} title="Verified results" hint="Calculated by the engine from the rows of the dataset.">
          <div className="space-y-6">
            {answer.results.map((result, index) => (
              <ResultView key={index} result={result} headingLevel={4} brief />
            ))}
          </div>
        </Part>
      )}
      {!!answer.observations.length && (
        <Part icon={<ShieldCheck size={18} className="text-good" aria-hidden />} title="Statistical observations" hint="What the calculated values show.">
          <TextList items={answer.observations} />
        </Part>
      )}
      {!!answer.interpretations.length && (
        <Part icon={<Sparkles size={18} className="text-brand" aria-hidden />} title="Possible interpretations" hint={`Written by ${model || "AI"}. These are ideas, not facts from the data.`}>
          <TextList items={answer.interpretations} />
        </Part>
      )}
      {!!answer.recommendations.length && (
        <Part icon={<Lightbulb size={18} className="text-brand" aria-hidden />} title="Recommendations" hint={`Suggestions by ${model || "AI"}. Check them before you act.`}>
          <TextList items={answer.recommendations} />
        </Part>
      )}
      {!!answer.limitations.length && (
        <Part icon={<TriangleAlert size={18} className="text-warn" aria-hidden />} title="Limitations" hint="What this answer cannot tell you.">
          <TextList items={answer.limitations} />
        </Part>
      )}
      <p className="border-t border-line pt-3 text-[0.88rem] text-muted">
        {answer.source.kind === "ai" ? `The question was understood by ${model}; the calculation was done by the engine.` : "Answered by the built-in analyst, without AI."}
      </p>
    </div>
  );
}

function Conversations({ list, current }: { list: ConversationRef[]; current?: string }) {
  const ws = useWorkspace();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [remove, setRemove] = useState<ConversationRef>();
  if (!list.length) return null;
  return (
    <aside className="card p-3" aria-label="Your conversations">
      <div className="mb-1 flex items-center justify-between gap-2 px-2">
        <h2 className="text-base">Your conversations</h2>
        {current && (
          <LinkButton small to={ws.to("/assistant")}>
            New
          </LinkButton>
        )}
      </div>
      <p className="mb-1 px-2 text-[0.85rem] text-muted">Only you can see them. The newest 100 are kept.</p>
      <ul className="max-h-[28rem] overflow-auto">
        {list.map((item) => (
          <li key={item.id} className={`flex items-center rounded-lg ${item.id === current ? "bg-brand-soft" : "hover:bg-canvas"}`}>
            <Link to={ws.to(`/assistant/${item.id}`)} aria-current={item.id === current ? "page" : undefined} className="min-w-0 grow rounded-lg px-2 py-1.5">
              <span className="block truncate">{item.title}</span>
              <span className="text-[0.85rem] text-muted">{timeAgo(item.updated_at)}</span>
            </Link>
            <IconButton label={`Delete “${item.title}”`} icon={Trash2} onClick={() => setRemove(item)} />
          </li>
        ))}
      </ul>
      {remove && (
        <Confirm
          title="Delete conversation"
          action="Delete"
          onClose={() => setRemove(undefined)}
          onConfirm={async () => {
            await api.delete(ws.api(`/assistant/conversations/${remove.id}`));
            void client.invalidateQueries({ queryKey: [ws.id, "conversations"] });
            if (remove.id === current) navigate(ws.to("/assistant"));
          }}
        >
          “{remove.title}” and its answers will be deleted. This cannot be undone.
        </Confirm>
      )}
    </aside>
  );
}
