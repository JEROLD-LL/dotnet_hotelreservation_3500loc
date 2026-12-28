// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace HotelReservation.Infrastructure.Persistence.Configurations;

/// <summary>
/// EF Core Fluent API mapping for the <see cref="Invoice"/> entity.
/// Reproduces the legacy EF6 mapping: table "Invoice", the identity primary key, the reservation reference,
/// the invoice date, subtotal, tax and total amounts and the required, max-length 32 invoice status code.
/// The Invoice-to-Payment relationship is configured by <see cref="PaymentConfiguration"/>.
/// </summary>
public sealed class InvoiceConfiguration : IEntityTypeConfiguration<Invoice>
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Applies the Invoice table mapping.
    /// </summary>
    /// <param name="builder">Entity type builder for <see cref="Invoice"/>.</param>
    public void Configure(EntityTypeBuilder<Invoice> builder)
    {
        // Legacy: [Table("Invoice")]
        builder.ToTable("Invoice");

        // Legacy: [Key] [Column("invoice_id")] [DatabaseGenerated(Identity)]
        builder.HasKey(i => i.InvoiceId);

        builder.Property(i => i.InvoiceId)
            .HasColumnName("invoice_id")
            .ValueGeneratedOnAdd();

        // Legacy: [Column("reservation_id")]
        builder.Property(i => i.ReservationId)
            .HasColumnName("reservation_id");

        // Legacy: [Column("invoice_date", TypeName = "date")]
        builder.Property(i => i.InvoiceDate)
            .HasColumnName("invoice_date")
            .HasColumnType("date");

        // Legacy: [Column("subtotal")]
        builder.Property(i => i.Subtotal)
            .HasColumnName("subtotal")
            .HasPrecision(18, 2);

        // Legacy: [Column("tax_amount")]
        builder.Property(i => i.TaxAmount)
            .HasColumnName("tax_amount")
            .HasPrecision(18, 2);

        // Legacy: [Column("total_amount")]
        builder.Property(i => i.TotalAmount)
            .HasColumnName("total_amount")
            .HasPrecision(18, 2);

        // Legacy: [Column("invoice_status")] [Required] [MaxLength(32)]
        builder.Property(i => i.InvoiceStatusCode)
            .HasColumnName("invoice_status")
            .IsRequired()
            .HasMaxLength(32);
    }

    // NEW METHODS GO HERE
}
