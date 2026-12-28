using HotelReservation.Application.DTOs;
// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;

namespace HotelReservation.Application.Identity;

/// <summary>
/// User maintenance use case (migrated from the legacy <c>UserAdminController.Save</c>).
/// Keeps the legacy control flow: load or create the user, assign the submitted values, parse the role,
/// hash a supplied password (or require one for a new user), then persist.
/// </summary>
public sealed class UserAdminService : IUserAdminService
{
    // NEW CONSTANTS GO HERE

    private readonly IUserRepository _userRepository;
    private readonly IPasswordHasher _passwordHasher;
    private readonly IUserReadRepository _userReadRepository;

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Initializes the service with its dependencies.
    /// </summary>
    /// <param name="userRepository">Write-side repository for users.</param>
    /// <param name="passwordHasher">Password hashing abstraction (legacy <c>AuthService.HashPassword</c>).</param>
    /// <param name="userReadRepository">Read-side repository for staff user listing (legacy <c>App.Users.FindAll</c>).</param>
    public UserAdminService(
        IUserRepository userRepository,
        IPasswordHasher passwordHasher,
        IUserReadRepository userReadRepository)
    {
        _userRepository = userRepository ?? throw new ArgumentNullException(nameof(userRepository));
        _passwordHasher = passwordHasher ?? throw new ArgumentNullException(nameof(passwordHasher));
        _userReadRepository = userReadRepository ?? throw new ArgumentNullException(nameof(userReadRepository));
    }

    /// <inheritdoc />
    public async Task<AdminUserListDto> ListUsersAsync(CancellationToken cancellationToken)
    {
        // Legacy: ViewBag.items = App.Users.FindAll();
        IReadOnlyList<UserDto> items = await _userReadRepository.FindAllAsync(cancellationToken);

        // Legacy: ViewBag.roles = System.Enum.GetNames(typeof(UserRole));
        IReadOnlyList<string> roles = Enum.GetNames(typeof(UserRole));

        return new AdminUserListDto(items, roles);
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task SaveUserAsync(SaveUserCommand command, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(command);

        // Legacy: User entity = id.HasValue ? App.Users.FindById(id.Value) : new User();
        User? entity = command.UserId.HasValue
            ? await _userRepository.FindByIdAsync(command.UserId.Value, cancellationToken)
            : new User();

        // Legacy: if (entity == null) { entity = new User(); }
        if (entity is null)
        {
            entity = new User();
        }

        // Legacy: entity.Username = Form("username").Trim();
        if (command.Username is null)
        {
            throw new ValidationException("username is required");
        }

        entity.Username = command.Username.Trim();

        // Legacy: entity.DisplayName = Form("display_name").Trim();
        if (command.DisplayName is null)
        {
            throw new ValidationException("display_name is required");
        }

        entity.DisplayName = command.DisplayName.Trim();

        // Legacy: entity.UserRole = StatusCodec.ParseRole(Form("user_role"));
        // A missing value is passed as empty so ParseRole raises the same "user_role is required" rule.
        entity.UserRole = StatusCodec.ParseRole(command.UserRole ?? string.Empty);

        // Legacy: entity.Active = Form("active") != null;
        entity.Active = command.Active;

        // Legacy: string password = Form("password");
        string? password = command.Password;

        if (!string.IsNullOrEmpty(password) && password.Trim().Length > 0)
        {
            // Legacy: entity.PasswordHash = AuthService.HashPassword(password);
            entity.PasswordHash = _passwordHasher.HashPassword(password);
        }
        else if (entity.UserId == 0)
        {
            // Legacy: throw new ValidationException("password is required for a new User");
            throw new ValidationException("password is required for a new User");
        }

        // Legacy: App.Users.Save(entity);
        await _userRepository.SaveAsync(entity, cancellationToken);
    }
}
