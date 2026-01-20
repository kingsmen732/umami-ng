import { NextAuthOptions } from "next-auth";
import GoogleProvider from "next-auth/providers/google";

const isProduction = process.env.NODE_ENV === "production";

export const authOptions: NextAuthOptions = {
  providers: [
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID!,
      clientSecret: process.env.GOOGLE_CLIENT_SECRET!,
    }),
  ],
  // Session security configuration
  session: {
    strategy: "jwt",
    maxAge: 24 * 60 * 60, // 24 hours - session expires after this
    updateAge: 60 * 60,   // 1 hour - refresh token every hour
  },
  // Secure cookie configuration
  cookies: {
    sessionToken: {
      name: isProduction
        ? "__Secure-next-auth.session-token"
        : "next-auth.session-token",
      options: {
        httpOnly: true,
        sameSite: "lax",
        path: "/",
        secure: isProduction,
      },
    },
    callbackUrl: {
      name: isProduction
        ? "__Secure-next-auth.callback-url"
        : "next-auth.callback-url",
      options: {
        httpOnly: true,
        sameSite: "lax",
        path: "/",
        secure: isProduction,
      },
    },
    csrfToken: {
      name: isProduction
        ? "__Host-next-auth.csrf-token"
        : "next-auth.csrf-token",
      options: {
        httpOnly: true,
        sameSite: "lax",
        path: "/",
        secure: isProduction,
      },
    },
  },
  callbacks: {
    async signIn({ user, account }) {
      if (account?.provider === "google") {
        const email = user.email;
        if (!email) return false;

        const allowedDomains = process.env.ALLOWED_DOMAINS?.split(",").map(d => d.trim()) || [];
        const userDomain = email.split("@")[1];

        if (allowedDomains.length > 0 && !allowedDomains.includes(userDomain)) {
          console.log(`Access denied for ${email}. Domain ${userDomain} not in allowed list.`);
          return false;
        }
      }
      return true;
    },
    async session({ session, token }) {
      // Add user ID to session for API authorization
      if (token.sub && session.user) {
        (session.user as { id?: string }).id = token.sub;
      }
      return session;
    },
    async jwt({ token, user, account }) {
      // 1. Persist user ID in token
      if (user) {
        token.sub = user.id;
      }

      // 2. Strict Domain Validation on EVERY token access
      const email = token.email;
      if (email) {
        const allowedDomains = process.env.ALLOWED_DOMAINS?.split(",").map(d => d.trim()) || [];
        const userDomain = email.split("@")[1];
        if (allowedDomains.length > 0 && !allowedDomains.includes(userDomain)) {
          // Invalidate token by throwing error or returning null (which NextAuth handles)
          // Throwing ensures the session becomes invalid
          throw new Error("Access denied: Domain no longer allowed");
        }
      }

      // 3. Add issued at time for token age validation
      if (!token.iat) {
        token.iat = Math.floor(Date.now() / 1000);
      }
      return token;
    },
  },
  // Security settings
  pages: {
    error: "/api/auth/signin", // Redirect to sign-in on error
  },
  debug: !isProduction,
};
