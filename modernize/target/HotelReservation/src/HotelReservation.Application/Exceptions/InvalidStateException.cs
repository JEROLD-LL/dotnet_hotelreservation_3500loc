using System;

// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Application.Exceptions;

/// <summary>
/// Lifecycle or state failure (maps to HTTP 409 Conflict at the API boundary).
/// </summary>
public class InvalidStateException : Exception
{
    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes a new instance of the <see cref="InvalidStateException"/> class with a descriptive message.
    /// </summary>
    /// <param name="message">The message describing the invalid state.</param>
    public InvalidStateException(string message)
        : base(message)
    {
    }

    // NEW METHODS GO HERE
}

// NEW TYPES GO HERE
