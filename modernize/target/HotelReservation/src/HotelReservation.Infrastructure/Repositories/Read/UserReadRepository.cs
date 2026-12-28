// NEW IMPORTS WILL BE ADDED HERE
using Dapper;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Identity;
using HotelReservation.Infrastructure.Configuration;

namespace HotelReservation.Infrastructure.Repositories.Read;

/// <summary>
/// Dapper read repository for staff user listing (migrated from legacy <c>UserRepository.FindAll</c>).
/// SELECT queries only; writes are handled by the EF Core write repository <see cref="HotelReservation.Infrastructure.Repositories.Write.UserRepository"/>.
/// </summary>
public sealed class UserReadRepository : IUserReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Equivalent of legacy <c>db.Users.OrderBy(u =&gt; u.Username).ToList()</c>.
    /// The password hash column is deliberately not selected, so the sanitized user data never contains it.
    /// </summary>
    private const string FindAllUsersSql = """
        SELECT CAST(u.user_id AS int) AS UserId,
               u.username AS Username,
               u.display_name AS DisplayName,
               u.user_role AS UserRoleCode,
               u.active AS Active
        FROM dbo.[User] AS u
        ORDER BY u.username;
        """;

    // NEW ATTRIBUTES GO HERE

    private readonly IConnectionFactory _connectionFactory;

    /// <summary>
    /// Initializes the repository with the connection factory.
    /// </summary>
    /// <param name="connectionFactory">Factory that creates SQL Server connections.</param>
    public UserReadRepository(IConnectionFactory connectionFactory)
    {
        _connectionFactory = connectionFactory ?? throw new ArgumentNullException(nameof(connectionFactory));
    }

    // NEW METHODS GO HERE

    /// <inheritdoc />
    public async Task<IReadOnlyList<UserDto>> FindAllAsync(CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindAllUsersSql,
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        // Legacy: .ToList()
        var users = await connection.QueryAsync<UserDto>(command);
        return users.ToList();
    }
}
