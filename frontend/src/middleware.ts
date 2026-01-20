import { NextRequest, NextResponse } from "next/server";
import { getToken } from "next-auth/jwt";

export async function middleware(request: NextRequest) {
    const token = await getToken({ req: request });

    // Check token exists and is not expired
    // token.exp is the expiration timestamp in seconds
    if (!token || (token.exp && Date.now() >= (token.exp as number) * 1000)) {
        if (request.nextUrl.pathname.startsWith("/api")) {
            return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
        }
        const signInUrl = new URL("/api/auth/signin", request.url);
        signInUrl.searchParams.set("callbackUrl", request.nextUrl.pathname);
        return NextResponse.redirect(signInUrl);
    }

    // Add security headers to response
    const response = NextResponse.next();
    response.headers.set("X-Content-Type-Options", "nosniff");
    response.headers.set("X-Frame-Options", "DENY");
    response.headers.set("X-XSS-Protection", "1; mode=block");

    // Pass internal secret and user email to backend for API routes
    if (request.nextUrl.pathname.startsWith("/api")) {
        const secret = process.env.INTERNAL_API_SECRET || "";
        const email = token.email || "";
        response.headers.set("X-Internal-Secret", secret);
        response.headers.set("X-User-Email", email);
    }

    return response;
}

export const config = {
    // Protect all routes except for auth-related ones, static assets, but INCLUDE /api (except /api/auth)
    matcher: ["/((?!api/auth|_next/static|_next/image|favicon.ico).*)"],
};
