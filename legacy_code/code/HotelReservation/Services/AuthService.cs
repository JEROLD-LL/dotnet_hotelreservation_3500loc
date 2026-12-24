using System.Security.Cryptography;
using System.Text;
using HotelReservation.Domain;
using HotelReservation.Exceptions;
using HotelReservation.Repositories;

namespace HotelReservation.Services
{
    public class AuthService
    {
        public const string SESSION_USER = "currentUser";

        private readonly UserRepository userRepository;

        public AuthService(UserRepository userRepository)
        {
            this.userRepository = userRepository;
        }

        public User Login(string username, string password)
        {
            if (string.IsNullOrEmpty(username) || username.Trim().Length == 0 || string.IsNullOrEmpty(password))
            {
                throw new ValidationException("username and password are required");
            }
            User user = this.userRepository.FindByUsername(username.Trim());
            if (user == null)
            {
                throw new ValidationException("Invalid username or password");
            }
            if (!user.IsActive())
            {
                throw new ValidationException("User is inactive");
            }
            if (HashPassword(password) != user.PasswordHash)
            {
                throw new ValidationException("Invalid username or password");
            }
            User sessionUser = new User();
            sessionUser.UserId = user.UserId;
            sessionUser.Username = user.Username;
            sessionUser.DisplayName = user.DisplayName;
            sessionUser.UserRole = user.UserRole;
            sessionUser.Active = true;
            sessionUser.PasswordHash = "";
            return sessionUser;
        }

        public void Logout()
        {
        }

        public static string HashPassword(string password)
        {
            SHA256 sha = SHA256.Create();
            try
            {
                byte[] bytes = sha.ComputeHash(Encoding.UTF8.GetBytes(password));
                StringBuilder hex = new StringBuilder();
                int i;
                for (i = 0; i < bytes.Length; i++)
                {
                    hex.Append(bytes[i].ToString("x2"));
                }
                return hex.ToString();
            }
            finally
            {
                sha.Dispose();
            }
        }
    }
}
