import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { useNavigate } from 'react-router-dom'
import { z } from 'zod'
import { Button } from '../components/ui/Button'
import { HexagonBackground } from '../components/ui/HexagonBackground'
import { Input } from '../components/ui/Input'
import { Logo } from '../components/ui/Logo'
import { useAuth } from '../app/AuthProvider'

const loginSchema = z.object({
  email: z.string().email('Bitte eine gueltige E-Mail eingeben.'),
  password: z.string().min(1, 'Passwort erforderlich.'),
})

export function LoginPage() {
  const { login } = useAuth()
  const navigate = useNavigate()
  // Mailstage master contract: login success always routes to /dashboard,
  // ignoring any prior location.state.from to avoid landing in a stale view.
  const redirectTo = '/dashboard'

  const [submitError, setSubmitError] = useState(null)

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({
    defaultValues: { email: '', password: '' },
    mode: 'onSubmit',
  })

  const onSubmit = async (values) => {
    setSubmitError(null)
    const parsed = loginSchema.safeParse(values)
    if (!parsed.success) {
      setSubmitError(parsed.error.issues[0]?.message ?? 'Ungueltige Eingabe.')
      return
    }
    try {
      await login(parsed.data.email, parsed.data.password)
      navigate(redirectTo, { replace: true })
    } catch (err) {
      const detail = err?.response?.data?.detail
      setSubmitError(
        detail === 'Invalid credentials'
          ? 'E-Mail oder Passwort ist falsch.'
          : detail || 'Login fehlgeschlagen. Bitte erneut versuchen.',
      )
    }
  }

  return (
    <div className="relative min-h-screen w-full overflow-hidden">
      <HexagonBackground />
      <main className="relative z-10 flex min-h-screen items-center justify-center px-4 py-10">
        <div className="w-full max-w-md">
          <div className="mb-8 flex justify-center">
            <Logo size={56} />
          </div>

          <div className="askb-card askb-glow p-8">
            <header className="mb-6 text-center">
              <h1 className="font-display text-2xl tracking-[0.2em] uppercase text-text-primary">
                Verwaltung
              </h1>
              <p className="mt-2 text-xs uppercase tracking-[0.28em] text-text-muted">
                Operations und Abrechnung
              </p>
            </header>

            <form
              onSubmit={handleSubmit(onSubmit)}
              className="flex flex-col gap-4"
              noValidate
            >
              <Input
                id="email"
                type="email"
                label="E-Mail"
                autoComplete="username"
                autoFocus
                placeholder="name@askb.eu"
                error={errors.email?.message}
                {...register('email', { required: 'E-Mail erforderlich.' })}
              />
              <Input
                id="password"
                type="password"
                label="Passwort"
                autoComplete="current-password"
                placeholder="••••••••"
                error={errors.password?.message}
                {...register('password', { required: 'Passwort erforderlich.' })}
              />

              {submitError && (
                <div className="rounded border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger">
                  {submitError}
                </div>
              )}

              <Button type="submit" disabled={isSubmitting} className="mt-2">
                {isSubmitting ? 'Anmelden ...' : 'Anmelden'}
              </Button>
            </form>
          </div>

          <p className="mt-6 text-center text-xs text-text-faint">
            ASKB Anlagenservice &middot; Verwaltung
          </p>
        </div>
      </main>
    </div>
  )
}
