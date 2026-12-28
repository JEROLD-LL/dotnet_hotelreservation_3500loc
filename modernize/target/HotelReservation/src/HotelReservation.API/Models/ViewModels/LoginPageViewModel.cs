// NEW IMPORTS WILL BE ADDED HERE
using System.Net;

namespace HotelReservation.API.Models.ViewModels;

/// <summary>
/// View model for the staff sign-in page (replaces the legacy <c>Views/Login/Login.cshtml</c> Razor view).
/// Rendering is presentation-only: the page holds no data access and no business logic.
/// </summary>
public sealed record LoginPageViewModel(string? ErrorMessage)
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Renders the full sign-in HTML document. Layout is disabled, exactly as in the legacy view.
    /// The error block is shown only when <see cref="ErrorMessage"/> is not null (legacy <c>ViewBag.error != null</c>).
    /// </summary>
    /// <returns>The complete HTML document for the sign-in page.</returns>
    public string ToHtml()
    {
        var errorBlock = ErrorMessage is null
            ? string.Empty
            : $"""<div class="flash err">{WebUtility.HtmlEncode(ErrorMessage)}</div>""" + "\n";

        return $$"""
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8" />
                <meta name="viewport" content="width=device-width, initial-scale=1" />
                <title>Sign in · Hotel Reservation</title>
                <link rel="stylesheet" href="/css/app.css?v=6" />
                <script src="/js/app.js?v=6" defer="defer"></script>
            </head>
            <body class="login-body">
            <section class="login-art">
                <div>
                    <p class="kicker" style="color:#e8d5a3">Hotel Reservation System</p>
                    <h1>Staff sign-in</h1>
                    <p>This is the hotel’s staff application. Each role opens a different set of screens. Hotel guests do not log in — front desk books for them.</p>
                    <div class="roles">
                        <article><b>Admin</b><p class="muted" style="color:#d9d0c4">Rooms and staff accounts. Inventory and access, nothing else.</p></article>
                        <article><b>Manager</b><p class="muted" style="color:#d9d0c4">Room types, rate plans, and seasonal windows. Pricing only.</p></article>
                        <article><b>User</b><p class="muted" style="color:#d9d0c4">Guests, availability, stays, check-in/out, invoices, and payments.</p></article>
                    </div>
                </div>
                <p class="muted" style="color:#cfc4b4">One property · one staff system</p>
            </section>
            <section class="login-panel">
                <div class="card">
                    <p class="kicker">Welcome back</p>
                    <h1>Open your workspace</h1>
                    <p class="lede">Use a demo chip below, or type a staff username.</p>
                    {{errorBlock}}<form method="post" action="/login">
                        <label>Username</label>
                        <input name="username" required="required" autocomplete="username" placeholder="e.g. user" />
                        <label>Password</label>
                        <input name="password" type="password" required="required" autocomplete="current-password" />
                        <p><button class="role" type="submit">Sign in</button></p>
                    </form>
                    <p class="muted">Demo sign-ins (click to fill)</p>
                    <div class="chips">
                        <button type="button" class="chip" data-fill-user="admin" data-fill-pass="admin123">Admin · admin123</button>
                        <button type="button" class="chip" data-fill-user="manager" data-fill-pass="manager123">Manager · manager123</button>
                        <button type="button" class="chip" data-fill-user="user" data-fill-pass="user123">Front desk · user123</button>
                    </div>
                </div>
            </section>
            </body>
            </html>
            """;
    }

    // NEW METHODS GO HERE
}
