// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.API.Authorization;

/// <summary>
/// Stateless URL helper migrated from the legacy LoginGateFilter.AppendContext method.
/// Builds application-relative redirect paths (e.g. /login, /forbidden) under the configured context path.
/// Used internally by the authorization layer; exposes no HTTP endpoint.
/// </summary>
public static class LoginGateUrlHelper
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Prefixes the given path with the context path. When the context is empty or the root ("/"),
    /// the path is returned unchanged; otherwise any trailing slashes on the context are trimmed before concatenation.
    /// </summary>
    /// <param name="context">The application context path (may be null, empty or "/").</param>
    /// <param name="path">The target path to append (e.g. "/login").</param>
    /// <returns>The combined path.</returns>
    public static string AppendContext(string context, string path)
    {
        if (string.IsNullOrEmpty(context) || context == "/")
        {
            return path;
        }

        return context.TrimEnd('/') + path;
    }

    // NEW METHODS GO HERE
}
