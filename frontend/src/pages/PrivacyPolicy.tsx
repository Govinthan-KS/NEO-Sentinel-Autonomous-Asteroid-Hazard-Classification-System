import { Navbar } from "@/components/layout/Navbar";
import { Footer } from "@/components/layout/Footer";
import { AnimatedBackground } from "@/components/layout/AnimatedBackground";

export function PrivacyPolicy() {
  return (
    <div className="relative min-h-screen bg-background overflow-hidden flex flex-col font-sans">
      <AnimatedBackground />
      <Navbar />

      <main className="flex-1 relative z-10 flex flex-col items-center pt-[100px] pb-20 px-6">
        <div className="w-full max-w-[800px] flex flex-col gap-8 bg-[rgba(150,190,255,0.02)] border border-[rgba(150,190,255,0.08)] rounded-2xl p-10 shadow-2xl backdrop-blur-sm">

          <h1 className="text-3xl md:text-4xl font-extrabold tracking-tight text-[#eef3ff] border-b border-[rgba(150,190,255,0.1)] pb-6 mb-4">
            Privacy Policy
          </h1>

          <div className="prose prose-invert max-w-none text-text-secondary leading-relaxed space-y-6">
            <p>
              Last updated: December 2026
            </p>

            <h2 className="text-xl font-bold text-[#eef3ff] mt-8 mb-4">1. Authentication and Account Data</h2>
            <p>
              NEO-Sentinel uses Google OAuth via Supabase Auth to authenticate access to protected prediction and dashboard features. When you sign in, Supabase Auth provides your authenticated user identifier, email address, and basic profile metadata (such as display name and avatar URL) solely to verify your session and isolate your personal workspace.
            </p>

            <h2 className="text-xl font-bold text-[#eef3ff] mt-8 mb-4">2. Private Prediction History &amp; Aggregate Telemetry</h2>
            <p>
              Asteroids classified while signed in are logged to your private per-user prediction history stored in Supabase PostgreSQL. Access to identifiable prediction history is strictly enforced per user on the backend so that no other user can query your personal runs.
            </p>
            <ul className="list-disc pl-5 mt-2 space-y-1">
              <li><strong>Legacy Aggregate Counts:</strong> Anonymized, unattributed aggregate counts from earlier system telemetry are preserved separately for high-level dashboard metrics and trend charts without exposing individual user records.</li>
              <li><strong>Retention Policy:</strong> A 30-day automated retention policy for identifiable prediction history is prepared in database configuration and pending owner activation.</li>
              <li><strong>No Third-Party Ad Tracking:</strong> We do not use third-party advertising cookies, cross-site trackers, or behavioral profiling scripts.</li>
            </ul>

            <h2 className="text-xl font-bold text-[#eef3ff] mt-8 mb-4">3. Support &amp; Contact Form Processing</h2>
            <p>
              Messages submitted through the Contact Support page (including your name, email, subject, and message body) are processed by our backend and delivered via Resend transactional email solely to respond to technical inquiries and support requests.
            </p>

            <h2 className="text-xl font-bold text-[#eef3ff] mt-8 mb-4">4. External Data Sources &amp; Open Source</h2>
            <p>
              Model training pipelines ingest public Near-Earth Object data from the NASA Near Earth Object Web Service (NeoWs) API. Code contributions, issues, and pull requests submitted to the GitHub repository are governed by GitHub&apos;s Privacy Policy and are publicly visible.
            </p>

            <h2 className="text-xl font-bold text-[#eef3ff] mt-8 mb-4">5. Contact and Data Rights</h2>
            <p>
              If you have questions about this Privacy Policy or wish to request deletion of your stored prediction history or support correspondence, please contact us via the Contact page or open an issue on the project repository.
            </p>
          </div>
        </div>
      </main>

      <Footer />
    </div>
  );
}
