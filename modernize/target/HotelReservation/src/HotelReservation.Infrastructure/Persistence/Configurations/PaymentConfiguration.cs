// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Domain.Entities;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Metadata.Builders;

namespace HotelReservation.Infrastructure.Persistence.Configurations;

/// <summary>
/// EF Core Fluent API mapping for the <see cref="Payment"/> entity.
/// Reproduces the legacy EF6 mapping: table "Payment", the identity primary key, the amount, the required
/// payment method (max 40), payment status code (max 32) and transaction reference (max 80) columns, and the
/// foreign key from payments to their invoice.
/// </summary>
public sealed class PaymentConfiguration : IEntityTypeConfiguration<Payment>
{
    // NEW CONSTANTS GO HERE

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Applies the Payment table mapping and the Invoice relationship.
    /// </summary>
    /// <param name="builder">Entity type builder for <see cref="Payment"/>.</param>
    public void Configure(EntityTypeBuilder<Payment> builder)
    {
        // Legacy: [Table("Payment")]
        builder.ToTable("Payment");

        // Legacy: [Key] [Column("payment_id")] [DatabaseGenerated(Identity)]
        builder.HasKey(p => p.PaymentId);

        builder.Property(p => p.PaymentId)
            .HasColumnName("payment_id")
            .ValueGeneratedOnAdd();

        // Legacy: [Column("invoice_id")] + [ForeignKey("InvoiceId")] Invoice
        builder.Property(p => p.InvoiceId)
            .HasColumnName("invoice_id");

        builder.HasOne(p => p.Invoice)
            .WithMany(i => i.Payments)
            .HasForeignKey(p => p.InvoiceId);

        // Legacy: [Column("amount")]
        builder.Property(p => p.Amount)
            .HasColumnName("amount")
            .HasPrecision(18, 2);

        // Legacy: [Column("payment_method")] [Required] [MaxLength(40)]
        builder.Property(p => p.PaymentMethod)
            .HasColumnName("payment_method")
            .IsRequired()
            .HasMaxLength(40);

        // Legacy: [Column("payment_status")] [Required] [MaxLength(32)]
        builder.Property(p => p.PaymentStatusCode)
            .HasColumnName("payment_status")
            .IsRequired()
            .HasMaxLength(32);

        // Legacy: [Column("payment_date")]
        builder.Property(p => p.PaymentDate)
            .HasColumnName("payment_date");

        // Legacy: [Column("transaction_reference")] [Required] [MaxLength(80)]
        builder.Property(p => p.TransactionReference)
            .HasColumnName("transaction_reference")
            .IsRequired()
            .HasMaxLength(80);
    }

    // NEW METHODS GO HERE
}
