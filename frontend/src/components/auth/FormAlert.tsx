interface FormAlertProps {
  variant: "error" | "success" | "info";
  message: string;
}

export function FormAlert({ variant, message }: FormAlertProps) {
  const styles =
    variant === "error"
      ? "border-red-200 bg-red-50 text-red-800"
      : variant === "success"
        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
        : "border-sky-200 bg-sky-50 text-sky-800";

  return (
    <div
      role={variant === "error" ? "alert" : "status"}
      className={`rounded-lg border px-3.5 py-2.5 text-sm ${styles}`}
    >
      {message}
    </div>
  );
}

