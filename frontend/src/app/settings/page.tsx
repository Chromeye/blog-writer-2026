import { BudgetRow } from "@/components/settings/BudgetRow";
import { SettingsForm } from "@/components/settings/SettingsForm";
import { UsageReport } from "@/components/settings/UsageReport";

export default function SettingsPage() {
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <div>
        <h1 className="font-heading text-4xl font-bold tracking-tight">Settings.</h1>
        <p className="mt-1 text-[15px] text-muted">
          Shared by everyone. Models are fixed per article when it starts; the other values apply from an
          article&apos;s next step.
        </p>
      </div>
      <SettingsForm />
      <BudgetRow />
      <UsageReport />
    </div>
  );
}
