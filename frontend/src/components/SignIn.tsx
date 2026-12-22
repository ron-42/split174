import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { call } from "@/lib/api";
import { Page } from "./Shell";
import { Button } from "./ui/button";
import { Field, Input } from "./ui/field";

export function SignIn() {
  const queries = useQueryClient();
  const login = useMutation({
    mutationFn: (password: string) => call("/login", { password }),
    onSuccess: () => queries.invalidateQueries(),
  });
  return (
    <Page title="Enter the demo password" lead="Live splits use a paid AI, so they need a password.">
      <form
        className="flex max-w-sm flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          login.mutate(String(new FormData(event.currentTarget).get("password")));
        }}
      >
        <Field id="password" label="Password" error={login.error?.message}>
          <Input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            aria-invalid={login.isError || undefined}
            aria-describedby="password-note"
          />
        </Field>
        <Button type="submit" variant="solid" disabled={login.isPending} className="self-start">
          {login.isPending ? "Checking…" : "Open the app"}
        </Button>
        <Button asChild variant="link" className="min-h-11 self-start">
          <Link to="/demo">Watch a recorded run instead</Link>
        </Button>
      </form>
    </Page>
  );
}
