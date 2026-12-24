using System;

namespace HotelReservation.Exceptions
{
    public class InvalidStateException : System.Exception
    {
        public InvalidStateException(string message)
            : base(message)
        {
        }

        public InvalidStateException(string message, System.Exception inner)
            : base(message, inner)
        {
        }
    }
}
